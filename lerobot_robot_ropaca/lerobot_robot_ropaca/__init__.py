"""An arm of ropaca's in LeRobot, as `--robot.type=ropaca`.

LeRobot only says where the joints should go. ropaca moves them, and its safety layer decides.
"""

import contextlib
import logging
import math
import threading
from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Any

import numpy as np
import typer
from lerobot.cameras import CameraConfig, make_cameras_from_configs
from lerobot.robots import Robot, RobotConfig
from lerobot.utils.decorators import check_if_already_connected, check_if_not_connected
from numpy.typing import NDArray

from ropaca import APP_NAME, adapter, library, own
from ropaca.cli import real
from ropaca.cli.commands import USUAL, live, stoppable
from ropaca.protocol import Refused
from ropaca.robot import Robot as ArmRobot
from ropaca.runtime.controller import PATIENCE, Controller, Hangs
from ropaca.runtime.run import connected, step_back, switch_on
from ropaca.safety import SafetyStop
from ropaca.sim import Simulation
from ropaca.types import TICK, Array, Backend, JointTargets, now

logger = logging.getLogger(__name__)

NOT_SET_UP = (
    "The arm {arm} isn't set up on this computer. Run `{app} setup`, or add --robot.sim=true to "
    "move a simulated one."
)
ABOUT_TO = """
LeRobot is about to move the {name} on {port}. {what}.
Speed: at most {speed:.0%} of what the arm may do.
It goes to wherever LeRobot says, at once, and {app} only keeps it inside its limits and off the
table and itself. Ctrl+C stops it, and so does `{app} stop` in another terminal. The space bar
doesn't. When LeRobot is done, it may move the arm back to where it began.
{stay}"""
ONLY_TOLD = (
    "Its servos can't say where they are. What LeRobot sees and records is only what they were "
    "told."
)


@RobotConfig.register_subclass("ropaca")
@dataclass(kw_only=True)
class RopacaConfig(RobotConfig):  # type: ignore[misc]
    arm: str | None = None  # a name or a folder, or else the arm that is set up
    sim: bool = False
    pictures: bool = True  # whether a simulated arm has its simulated cameras
    view: bool = False  # whether to show a simulated arm in the browser
    shrink: int = 1  # makes each picture this many times narrower and lower
    speed: float = real.FIRST_SPEED  # caps every movement, from 0 to 1
    fps: float = 30  # the same as the program's own
    # The first action means "stay here", and all others count from there. For a leader arm.
    follow_from_here: bool = False
    cameras: dict[str, CameraConfig] = field(default_factory=dict)

    def __post_init__(self) -> None:
        super().__post_init__()
        if not 0 < self.speed <= 1:
            raise ValueError(f"The speed has to be above 0 and at most 1, but it is {self.speed}.")
        if not 0 < self.fps <= 1 / TICK:
            raise ValueError(f"fps can be at most {1 / TICK:.0f}, but it is {self.fps}.")
        if self.shrink < 1:
            raise ValueError(f"A picture can't be shrunk {self.shrink} times.")
        if self.sim and self.cameras:
            raise ValueError("A simulated arm has cameras of its own, so leave out `cameras`.")


class Ropaca(Robot):  # type: ignore[misc]
    config_class = RopacaConfig
    name = "ropaca"
    supports_position_hold = True
    record_sent_action = True

    last: "Ropaca | None" = None  # the newest one, for whoever moves it with the keyboard
    _open: contextlib.ExitStack | None = None

    def __init__(self, config: RopacaConfig) -> None:
        super().__init__(config)
        self.config, self._own = config, own.config()
        usual = self._own.arm if self._own else USUAL
        arm = library.arm_name(config.arm) if config.arm else usual
        if not config.sim and (self._own is None or self._own.arm != arm):
            raise ValueError(NOT_SET_UP.format(arm=arm, app=APP_NAME))
        self._robot = library.arm(arm)
        # So that nobody takes its datasets for some of LeRobot's own SO-101, with other zeros, or
        # simulated ones for real ones.
        simulated = "_simulated" if config.sim else ""
        self.robot_type = f"ropaca_{self._robot.profile.model}{simulated}"
        self._names = [f"{name}.pos" for name in adapter.names(self._robot)]
        self._simulation = Simulation(self._robot) if config.sim else None
        self.cameras: dict[str, Any] = make_cameras_from_configs(config.cameras)
        self._shapes = {role: (each.height, each.width, 3) for role, each in self.cameras.items()}
        if self._simulation and config.pictures:
            self.cameras = self._simulation.cameras
            lenses = {role: camera.lens for role, camera in self.cameras.items()}
            self._shapes = {role: (lens.height, lens.width, 3) for role, lens in lenses.items()}
        for role, (height, width, _) in self._shapes.items():
            if height % config.shrink or width % config.shrink:
                raise ValueError(f"{width}x{height} pixels can't be shrunk {config.shrink} times.")
            self._shapes[role] = (height // config.shrink, width // config.shrink, 3)
        Ropaca.last = self

    @property
    def observation_features(self) -> dict[str, Any]:
        return {**self.action_features, **self._shapes}

    @property
    def action_features(self) -> dict[str, Any]:
        return dict.fromkeys(self._names, float)

    @property
    def is_connected(self) -> bool:
        return self._open is not None

    @property
    def is_calibrated(self) -> bool:
        return True  # or `connect` refuses

    def calibrate(self) -> None:
        """`ropaca setup` does that."""

    def configure(self) -> None:
        """Nothing to do."""

    @check_if_already_connected  # type: ignore[untyped-decorator]
    def connect(self, calibrate: bool = True) -> None:
        """With a real arm, a person at a terminal has to agree. Nothing does that for them."""
        robot, limp, stop = self._robot, False, threading.Event()
        with contextlib.ExitStack() as stack:
            backend: Backend
            if self._simulation:
                backend = self._simulation
                show = stack.enter_context(live(self.config.view, print))
                stack.enter_context(show(self._simulation))
            else:
                stop = stack.enter_context(stoppable(real=True))
                for camera in self.cameras.values():
                    camera.connect()
                    stack.callback(camera.disconnect)
                robot, backend, limp = self._ask()
            safety = self._safety = stack.enter_context(
                connected(backend, robot, self.config.speed, logger.warning)
            )
            if not self.config.sim:
                stack.enter_context(real.reachable("LeRobot", safety, stop))
            switch_on(safety, stop, print)
            if not self.config.sim:
                stack.callback(print, real.how_to_let_go(robot))
            self._controller = stack.enter_context(
                Controller(
                    safety,
                    live=not self.config.sim,
                    limit=math.inf,
                    stop=stop,
                    on_tick=lambda state, sent: None,
                )
            )
            if limp:
                step_back(self._controller, print)
            self._adapter = adapter.Adapter(robot, self.config.fps, self.config.speed)
            self._low, self._high = (
                np.array(self._adapter.state(JointTargets(joints, gripper)))
                for joints, gripper in zip(robot.limits.T, (0, 1), strict=True)
            )
            self._offset: Array | None = None
            self._thread = threading.get_ident()
            self._open = stack.pop_all()

    def _ask(self) -> tuple[ArmRobot, Backend, bool]:
        """The arm that is set up, and whether it is limp. Nobody gets it without a person's yes."""
        assert self._own  # noqa: S101 - or there would be no object
        try:
            mine = real.mine(self._robot, self._own)
            robot, port = mine.robot, self._own.port
            holds = real.still_holds(robot, port)
            print(
                ABOUT_TO.format(
                    name=robot.profile.display_name,
                    port=port,
                    what=mine.what,
                    speed=self.config.speed,
                    app=APP_NAME,
                    stay=real.stay(robot, holds=holds),
                )
            )
            for note in (*mine.notes, *([ONLY_TOLD] if robot.profile.controller.guesses else [])):
                print(note)
            real.ask_to_begin()
        except typer.Exit as refused:  # it has already said why
            raise SystemExit(refused.exit_code) from None
        return robot, mine.backend, not (holds or real.is_in_ros(robot))

    @check_if_not_connected  # type: ignore[untyped-decorator]
    def get_observation(self) -> dict[str, Any]:
        self._check()
        numbers = self._adapter.state(self._controller.state)
        return {**dict(zip(self._names, numbers, strict=True)), **self._look()}

    @check_if_not_connected  # type: ignore[untyped-decorator]
    def send_action(self, action: dict[str, Any]) -> dict[str, Any]:
        """Returns where this tells the arm to be when the next action is due. That is nearer than
        `action` if the arm can't get there in time. The safety layer may still hold it back."""
        self._check()
        if set(action) != set(self._names):
            raise ValueError(
                f"This arm takes {', '.join(self._names)}, and got {', '.join(action)}."
            )
        wanted = np.array([float(action[name]) for name in self._names])
        if self.config.follow_from_here:
            if self._offset is None:
                self._offset = self._adapter.state(self._controller.sent) - wanted
                self._offset[-1] = 0  # every gripper is closed at 0 and open at 100
            wanted += self._offset
        if np.isfinite(wanted).all():  # or else `steer` refuses it
            wanted = np.clip(wanted, self._low, self._high)
        end = self._adapter.steer(self._controller, [wanted.tolist()], waits=self.config.sim)
        return dict(zip(self._names, self._adapter.state(end), strict=True))

    @check_if_not_connected  # type: ignore[untyped-decorator]
    def disconnect(self) -> None:
        """The arm stops, and holds its position."""
        stack, self._open = self._open, None
        assert stack  # noqa: S101
        if times := self._adapter.too_fast:
            logger.warning("LeRobot asked for more speed than this arm may have, %d times.", times)
        with stack:
            try:
                self._check()
            except Hangs:
                raise  # so that nothing here waits for the arm's driver
            except (Refused, SafetyStop):
                pass  # LeRobot has heard it already

    def _check(self) -> None:
        """Raises the reason why the arm doesn't move any more, if there is one."""
        self._controller.check()
        if not self._simulation and now() - self._controller.state.time > PATIENCE:
            raise Hangs

    def _look(self) -> dict[str, Any]:
        return {role: _shrunk(image, self.config.shrink) for role, image in self._images()}

    def _images(self) -> Iterator[tuple[str, NDArray[np.uint8]]]:
        if not self._simulation:
            for role, camera in self.cameras.items():
                yield role, camera.read_latest()
            return
        if self.cameras and threading.get_ident() != self._thread:
            raise RuntimeError("Only the thread that has connected a simulated arm can see it.")
        for role, camera in self.cameras.items():
            yield role, camera.take().image

    # --- For the keyboard, which goes on from where the arm is ---

    @property
    def arm(self) -> ArmRobot:
        return self._robot

    @property
    def ticks(self) -> float:
        """How many ticks one action lasts."""
        return 1 / (self.config.fps * TICK)

    def targets(self) -> tuple[JointTargets, JointTargets]:
        """Where the arm was last told to go, and how far the safety layer has let it."""
        return self._adapter.aim or self._controller.sent, self._controller.sent

    def obstacle(self, joints: Array, gripper: float) -> str | None:
        return self._safety.obstacle(joints, gripper)

    def as_action(self, targets: JointTargets) -> dict[str, float]:
        return dict(zip(self._names, self._adapter.state(targets), strict=True))


def _shrunk(image: NDArray[np.uint8], times: int) -> NDArray[np.uint8]:
    """The mean of the pixels that become one, as when a model runs in ropaca."""
    if times == 1:
        return image
    height, width, _ = image.shape
    blocks = image.reshape(height // times, times, width // times, times, 3)
    small: NDArray[np.uint8] = blocks.mean(axis=(1, 3)).round().astype(np.uint8)
    return small


# At the end, because it needs what is above. LeRobot finds it by its name.
from lerobot_robot_ropaca.keyboard import RopacaKeys, RopacaKeysConfig  # noqa: E402

__all__ = ["Ropaca", "RopacaConfig", "RopacaKeys", "RopacaKeysConfig"]
