"""A simulated arm on a table, with cameras. To the rest of ropaca it is one more arm."""

import math
import sys
import warnings
import weakref
from collections.abc import Callable, Mapping, Sequence

import mujoco
import numpy as np
from numpy.typing import NDArray

from ropaca import frames
from ropaca.objects import Thing
from ropaca.protocol import Pose, SceneObject
from ropaca.robot import PREFIX, Robot
from ropaca.schemas.skill import Area
from ropaca.sim import scene
from ropaca.types import (
    TICK,
    Array,
    Before,
    JointTargets,
    Lens,
    RobotInfo,
    RobotState,
    StopMode,
    View,
    ignore,
)

# A real camera's picture has noise, and ropaca never knows exactly where the camera is. Without
# these two, results in simulation would look better than they deserve.
IMAGE_NOISE = 3.0  # of 255
PLACE_ERROR = 0.001  # metres
ANGLE_ERROR = math.radians(0.15)

# A pen draws from this far above the paper, because its tip is soft and gives way.
TOUCHES = 0.002

ALL_MOTORS = 2**31 - 1

# What MuJoCo reports when its numbers have run away. It then starts again from the beginning.
BROKEN = (
    mujoco.mjtWarning.mjWARN_BADQPOS,
    mujoco.mjtWarning.mjWARN_BADQVEL,
    mujoco.mjtWarning.mjWARN_BADQACC,
)


class Simulation:
    """A Backend. The world stands still until `write`, and then moves on by one tick.

    The seed decides the light, colours, friction and camera errors. The same seed and the same
    commands always give the same run. Always disconnect it, on the thread that took the pictures.
    """

    def __init__(self, robot: Robot, objects: Sequence[SceneObject] = (), *, seed: int = 0) -> None:
        self.robot = robot
        self.objects = tuple(thing for thing in objects if thing.shape != scene.PEN)
        self.chance = np.random.default_rng(seed)
        self.model: mujoco.MjModel = scene.build(robot, objects, self.chance).compile()
        self.data = mujoco.MjData(self.model)
        self.cameras = {
            camera.role: SimulatedCamera(self, camera.role, camera.min_width, camera.min_height)
            for camera in robot.profile.cameras
            if camera.mount == "fixed"
        }
        # Called after every tick, for example to show the arm to someone.
        self.after_tick: Callable[[], None] = lambda: None

        joints = [self.model.joint(name) for name in (*robot.joints, robot.gripper)]
        self._motors = [self.model.actuator(joint.name).id for joint in joints]
        self._places = [joint.qposadr[0] for joint in joints]
        # What the gripper's motor has to be told so that it rests closed, and open.
        motor = self.model.actuator(robot.gripper)
        offset, slope = motor.biasprm[:2]
        self._closed, self._open = (
            -(offset + slope * scene.motor_lengths(robot, self.model, opening)[motor.id])
            / motor.gainprm[0]
            for opening in (0, 1)
        )
        self._renderers: dict[tuple[int, int], mujoco.Renderer] = {}
        # Whose each shape is: -1 is the arm's, 1 is the first object's, and 0 is anything else's.
        names = [self.model.body(body).name for body in self.model.geom_bodyid]
        mine = [scene.OBJECT + thing.name for thing in self.objects]
        self._owners = np.array(
            [
                -1 if name.startswith(PREFIX) else mine.index(name) + 1 if name in mine else 0
                for name in names
            ]
        )
        self.touched: list[str] = []  # what the arm has touched, in the order of the first time
        self.pressed: list[str] = []  # every time that a button went down
        self.drawn: list[tuple[float, float]] = []  # where the pen was while it touched the table
        self._buttons = {
            thing.name: self.model.joint(scene.OBJECT + thing.name).qposadr[0]
            for thing in self.objects
            if thing.shape == "button"
        }
        self._down: set[str] = set()
        self._pen = any(thing.shape == scene.PEN for thing in objects)
        self._dots = 0

    # --- Backend ---

    def connect(self) -> RobotInfo:
        """Puts everything back where it started, with the arm at home and its gripper closed."""
        mujoco.mj_resetData(self.model, self.data)
        self.model.opt.disableactuator = ALL_MOTORS
        arm = self.robot.model
        for i, place in enumerate(self.robot.qpos(self.robot.home, 0)):
            self.data.joint(arm.joint(i).name).qpos = place
        self._hold()
        mujoco.mj_forward(self.model, self.data)
        self.touched, self.pressed, self.drawn = [], [], []
        self._down, self._dots = set(), 0
        return RobotInfo(f"{self.robot.profile.display_name} (simulated)", simulated=True)

    def enable(self, before: Before = ignore) -> None:
        self._hold()
        self.model.opt.disableactuator = 0

    def read(self) -> RobotState:
        *joints, finger = self.data.qpos[self._places]
        return RobotState(self.data.time, np.array(joints), self.robot.opening(finger))

    def write(self, targets: JointTargets) -> None:
        self._tell(targets.joints, targets.gripper)
        mujoco.mj_step(self.model, self.data, nstep=round(TICK / scene.STEP))
        if any(self.data.warning[kind].number for kind in BROKEN):
            raise RuntimeError("The simulation broke down: something in it moved impossibly fast.")
        self.touched += [name for name in self.touching() if name not in self.touched]
        self._notice_buttons()
        if self._pen:
            self._draw()
        self.after_tick()

    def stop(self, mode: StopMode) -> None:
        self._hold()
        self.model.opt.disableactuator = ALL_MOTORS if mode == "release" else 0

    def disconnect(self) -> None:
        for renderer in self._renderers.values():
            renderer.close()
        self._renderers.clear()

    def _hold(self) -> None:
        now = self.read()
        self._tell(now.joints, now.gripper)

    def _tell(self, joints: Array, opening: float) -> None:
        gripper = self._closed + opening * (self._open - self._closed)
        self.data.ctrl[self._motors] = [*joints, gripper]

    def _notice_buttons(self) -> None:
        for name, place in self._buttons.items():
            depth = -self.data.qpos[place] / scene.TRAVEL
            if depth > 0.6 and name not in self._down:
                self._down.add(name)
                self.pressed.append(name)
            elif depth < 0.3:
                self._down.discard(name)

    def _draw(self) -> None:
        x, y, z = self.data.site(scene.PEN).xpos.tolist()
        if z > TOUCHES:
            return
        self.drawn.append((x, y))
        dots = self.data.mocap_pos
        if self._dots and math.dist((x, y), dots[self._dots - 1][:2]) < scene.APART:
            return
        if self._dots < len(dots):  # with more than that, only the picture stays incomplete
            dots[self._dots] = x, y, 0.0002
            self._dots += 1

    # --- What only a simulation can do ---

    def truth(self) -> dict[str, Pose]:
        """Where the objects really are. This is for judging a run, and never for a skill."""
        found = {}
        for thing in self.objects:
            body = self.data.body(scene.OBJECT + thing.name)
            found[thing.name] = Pose(position=tuple(body.xpos), rotation=tuple(body.xquat))
        return found

    def touching(self) -> list[str]:
        """The objects that any part of the arm touches now. For judging a run, like `truth`."""
        pairs = self._owners[self.data.contact.geom]
        found = pairs[pairs.min(axis=1, initial=0) < 0].max(axis=1, initial=0)
        return [self.objects[number - 1].name for number in np.unique(found) if number]

    def picture(
        self,
        width: int = 1280,
        height: int = 960,
        areas: Mapping[Thing, Area] | None = None,
        lines: Sequence[Array] = (),
    ) -> NDArray[np.uint8]:
        """The scene from its best side, for people. `areas` are painted on the table, each in the
        colour of what belongs there, and so are `lines`, in metres."""
        return self.render(scene.SHOW, width, height, areas, lines)

    def render(
        self,
        camera: str,
        width: int,
        height: int,
        areas: Mapping[Thing, Area] | None = None,
        lines: Sequence[Array] = (),
    ) -> NDArray[np.uint8]:
        """Always call this from the same thread. On a Mac, MuJoCo hangs if you don't."""
        size = (width, height)
        if size not in self._renderers:
            self._renderers[size] = renderer_for(self.model, height, width)
        renderer = self._renderers[size]
        renderer.update_scene(self.data, camera)
        for thing, area in (areas or {}).items():
            scene.paint(renderer.scene, thing.colour, area)
        for line in lines:
            scene.trace(renderer.scene, line)
        image: NDArray[np.uint8] = renderer.render()
        return image


def renderer_for(model: mujoco.MjModel, height: int, width: int) -> mujoco.Renderer:
    """Raises OSError with a sentence for the user."""
    try:
        with warnings.catch_warnings():
            # GLFW's, only on Windows. The same comes as an error right after them.
            warnings.filterwarnings("ignore", r"\(\d+\) b['\"]")
            return mujoco.Renderer(model, height, width)
    except Exception as error:  # each system has its own kind of error
        what = "OpenGL doesn't work on this computer, so nobody can draw what a camera would see. "
        if sys.platform == "linux":
            what += "On Ubuntu and Debian, `sudo apt-get install libegl1 libgl1-mesa-dri` helps. "
        elif sys.platform == "win32":
            what += "A newer driver for the graphics card may help. "
        raise OSError(f"{what}MuJoCo says: {error}") from error


class SimulatedCamera:
    """A camera on a stand beside the table."""

    def __init__(self, simulation: Simulation, role: str, width: int, height: int) -> None:
        # An ordinary reference would make a circle, which Python clears up later and on any thread.
        # On a Mac, clearing up a renderer on another thread than its own hangs the program.
        self._simulation: Simulation = weakref.proxy(simulation)
        self._name = scene.CAMERA + role
        focal = height / 2 / math.tan(scene.CAMERA_VIEW / 2)
        # In OpenCV's terms, the middle of the first pixel is 0 and not a half.
        self.lens = Lens(width, height, focal, focal, (width - 1) / 2, (height - 1) / 2)
        chance = simulation.chance
        self._moved = chance.normal(0, PLACE_ERROR, 3)
        roll, pitch, yaw = chance.normal(0, ANGLE_ERROR, 3)
        self._turned = frames.matrix(frames.from_rpy(roll, pitch, yaw))

    def take(self) -> View:
        simulation, lens = self._simulation, self.lens
        image = simulation.render(self._name, lens.width, lens.height)
        noise = simulation.chance.standard_normal(image.shape, np.float32) * IMAGE_NOISE
        camera = simulation.data.camera(self._name)
        return View(
            image=np.clip(image + noise, 0, 255).astype(np.uint8),
            time=simulation.data.time,
            lens=lens,
            position=camera.xpos + self._moved,
            # From MuJoCo's camera frame, which looks along -z with +y up.
            rotation=self._turned @ camera.xmat.reshape(3, 3) @ np.diag([1, -1, -1]),
        )
