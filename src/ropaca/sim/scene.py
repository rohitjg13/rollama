"""What a simulated arm stands on and works with: a table, light, cameras and a few objects.

Everything is worked out from the arm's own profile, so that an arm nobody has thought of yet gets a
scene that suits it.
"""

import colorsys
import itertools
import math
from collections.abc import Sequence

import mujoco
import numpy as np

from ropaca import frames
from ropaca.objects import Colour
from ropaca.protocol import SceneObject
from ropaca.robot import TOOL, Robot
from ropaca.schemas.skill import Area
from ropaca.types import Array, Lens

# Seconds. At twice this, things slowly slip out of the fingers.
STEP = 0.005

# A camera stands straight ahead of the arm and looks back down at the table. From lower down, the
# hand would hide more of the table. From higher up, the arm itself would. Learned skills that say
# which part of the table they know also count on these two numbers and on `_stand`.
CAMERA_ANGLE = math.radians(50)
CAMERA_VIEW = math.radians(45)  # from the bottom of the picture to the top
# From MuJoCo's camera frame, which looks along -z with +y up, to OpenCV's.
TURN = np.diag([1, -1, -1])

# The view for people: from one side, a little above, and close enough to see what the hand does.
SHOW_SIDE, SHOW_ANGLE = math.radians(-52), math.radians(18)
SHOW_VIEW = math.radians(30)
SHOW_PART = (0.62, 0.46, 1)  # of the table

# The largest picture that anyone can ask for.
MAX_WIDTH, MAX_HEIGHT = 1920, 1440

TABLE = "table"
OBJECT = "object/"
CAMERA = "camera/"
SHOW = "show"

# A button goes down this far, and pushes back with one newton at the top and two at the bottom.
TRAVEL = 0.004
PUSH_BACK = 1.0

PEN = "pen"
INK = "ink/"
# How many dots of ink there are to draw with, how wide one is, and how far apart they are.
DOTS, DOT, APART = 600, 0.0025, 0.002
UNUSED = (0, 0, -0.1)  # where it waits, under the table

DENSITY = 770  # kg/m3, about that of a wooden toy block: a 25 mm cube weighs 12 g
GRIP_FORCE = 10.0  # newtons, for an arm whose model has no motors of its own, or very weak ones
CUBE = 0.025  # and that is for something this wide

# Hue, saturation and brightness, from 0 to 1.
PAINT: dict[Colour, tuple[float, float, float]] = {
    "red": (0.0, 0.88, 0.82),
    "orange": (0.075, 0.92, 0.94),
    "yellow": (0.14, 0.88, 0.95),
    "green": (0.38, 0.80, 0.58),
    "blue": (0.60, 0.85, 0.78),
    "purple": (0.77, 0.65, 0.62),
}


def build(
    robot: Robot,
    objects: Sequence[SceneObject],
    chance: np.random.Generator,
    area: Area | None = None,
) -> mujoco.MjSpec:
    """The arm on its table. `chance` varies the light, the colours and how slippery things are.

    The table and the cameras suit what this arm can reach, or an `area` if there is one."""
    area = area or workspace(robot)
    scene = mujoco.MjSpec()
    # The settings that MuJoCo's documentation recommends for holding things. With its other
    # integrators, a thing creeps out of a hand whose arm has strongly damped motors.
    option = scene.option
    option.timestep, option.cone, option.impratio = STEP, mujoco.mjtCone.mjCONE_ELLIPTIC, 10
    option.integrator = mujoco.mjtIntegrator.mjINT_DISCRETE

    _add_table_and_light(scene, area, chance)
    for thing in objects:
        if thing.shape != PEN:
            _add_object(scene, thing, chance)
    robot.add_to(scene)
    for linkage in scene.equalities:
        # Rods or gears move these fingers together. They don't give way when they hold a cube.
        linkage.solimp[:2] = 0.99, 0.999
    for thing in objects:
        if thing.shape == PEN:
            _add_pen(scene, robot, thing)
    _let_the_arm_turn_on_its_base(scene)
    _add_motors(scene, robot)
    _add_cameras(scene, robot, area)
    return scene


def workspace(robot: Robot) -> Area:
    """The part of the table where this arm may work."""
    box = robot.profile.limits.workspace_mm
    return Area(x_mm=(box.min[0], box.max[0]), y_mm=(box.min[1], box.max[1]))


def camera(area: Area, width: int, height: int) -> tuple[Lens, Array, Array]:
    """The lens, position and rotation of a camera that just sees this part of the table, as in
    `View`."""
    position, rotation = _stand(_corners(area), 0, CAMERA_ANGLE, CAMERA_VIEW, width / height)
    return lens(width, height), position, rotation @ TURN


def lens(width: int, height: int) -> Lens:
    focal = height / 2 / math.tan(CAMERA_VIEW / 2)
    # In OpenCV's terms, the middle of the first pixel is 0 and not a half.
    return Lens(width, height, focal, focal, (width - 1) / 2, (height - 1) / 2)


def paint(picture: mujoco.MjvScene, colour: Colour, area: Area) -> None:
    """Mark an area on the table in one picture. The arm's cameras don't see it."""
    (near, far), (right, left) = np.array([area.x_mm, area.y_mm]) / 1000
    mujoco.mjv_initGeom(
        picture.geoms[picture.ngeom],
        type=mujoco.mjtGeom.mjGEOM_BOX,
        size=np.array([(far - near) / 2, (left - right) / 2, 0.0005]),
        pos=np.array([(near + far) / 2, (left + right) / 2, 0]),
        mat=np.eye(3).ravel(),
        rgba=np.array([*colorsys.hsv_to_rgb(*PAINT[colour]), 0.35], np.float32),
    )
    picture.ngeom += 1


def trace(picture: mujoco.MjvScene, line: Array) -> None:
    """Mark where a line should be drawn, in one picture."""
    for start, end in itertools.pairwise(line):
        geom = picture.geoms[picture.ngeom]
        capsule, grey = mujoco.mjtGeom.mjGEOM_CAPSULE, np.array([0.3, 0.3, 0.3, 0.6], np.float32)
        mujoco.mjv_initGeom(geom, capsule, np.zeros(3), np.zeros(3), np.eye(3).ravel(), grey)
        mujoco.mjv_connector(geom, capsule, 0.001, np.array([*start, 0]), np.array([*end, 0]))
        picture.ngeom += 1


def _corners(area: Area) -> Array:
    xs, ys = np.array([area.x_mm, area.y_mm]) / 1000
    return np.array([(x, y, 0) for x in xs for y in ys])


def _add_table_and_light(scene: mujoco.MjSpec, area: Area, chance: np.random.Generator) -> None:
    low, *_, high = _corners(area)
    start, end = min(low[0], -0.12) - 0.05, high[0] + 0.10
    width = max(-low[1], high[1]) + 0.10
    world = scene.worldbody
    world.add_body(name=TABLE).add_geom(
        name=TABLE,
        type=mujoco.mjtGeom.mjGEOM_BOX,
        size=((end - start) / 2, width, 0.015),
        pos=((start + end) / 2, 0, -0.015),
        rgba=(0.91, 0.90, 0.87, 1),
        friction=(1, 0.005, 0.0001),
    )

    brightness = chance.uniform(0.8, 1.05)
    side, slope = chance.uniform(-1, 1), chance.uniform(0.35, 0.75)
    head = scene.visual.headlight
    head.ambient[:], head.diffuse[:], head.specular[:] = 0.50 * brightness, 0.38 * brightness, 0
    direction = np.array([-0.35 * slope, side * slope, -1])
    world.add_light(
        name="lamp",
        type=mujoco.mjtLightType.mjLIGHT_DIRECTIONAL,
        pos=(end / 2, 0, 0) - 1.5 * direction,
        dir=direction,
        diffuse=[0.42 * brightness] * 3,
        specular=[0.15] * 3,
        castshadow=True,
    )
    # Shadows are drawn for this part of the scene. The smaller it is, the finer their edges.
    scene.visual.quality.shadowsize, scene.visual.map.shadowclip = 4096, 0.5
    scene.add_texture(
        name="sky",
        type=mujoco.mjtTexture.mjTEXTURE_SKYBOX,
        builtin=mujoco.mjtBuiltin.mjBUILTIN_GRADIENT,
        rgb1=(0.95, 0.96, 0.97),
        rgb2=(0.72, 0.77, 0.82),
        width=256,
        height=1536,
    )


def _add_object(scene: mujoco.MjSpec, thing: SceneObject, chance: np.random.Generator) -> None:
    name = OBJECT + thing.name
    hue, saturation, brightness = PAINT[thing.colour]
    paint = colorsys.hsv_to_rgb(
        (hue + chance.uniform(-0.012, 0.012)) % 1,
        saturation * chance.uniform(0.9, 1.05),
        brightness * chance.uniform(0.85, 1.05),
    )
    ball, button = thing.shape == "ball", thing.shape == "button"
    body = scene.worldbody.add_body(
        name=name,
        pos=thing.position,
        quat=(math.cos(thing.turn / 2), 0, 0, math.sin(thing.turn / 2)),
    )
    shape, size = mujoco.mjtGeom.mjGEOM_BOX, [side / 2 for side in thing.size]
    if button:
        # It goes down into the table, as a real one goes into its case.
        body.add_joint(
            name=name,
            type=mujoco.mjtJoint.mjJNT_SLIDE,
            axis=(0, 0, 1),
            limited=True,
            range=(-TRAVEL, 0),
            stiffness=PUSH_BACK / TRAVEL,
            springref=TRAVEL,
            damping=5,
        )
        scene.add_exclude(bodyname1=TABLE, bodyname2=name)
        shape, size = mujoco.mjtGeom.mjGEOM_CYLINDER, [size[0], size[2], 0]
    else:
        body.add_freejoint(name=name)
    body.add_geom(
        name=name,
        type=mujoco.mjtGeom.mjGEOM_SPHERE if ball else shape,
        size=size,
        rgba=(*paint, 1),
        density=DENSITY,
        condim=6,  # with friction against rolling, or a ball would never lie still
        friction=(chance.uniform(0.6, 1.2), 0.005, 0.0005),
    )


def _add_pen(scene: mujoco.MjSpec, robot: Robot, pen: SceneObject) -> None:
    """A pen that is part of the hand, and ink that waits under the table until it is needed.

    Nothing can push this pen. A real one gives way a little when it touches the paper.
    """
    tool, ink = scene.site(TOOL), (*colorsys.hsv_to_rgb(*PAINT[pen.colour]), 1)
    forward = frames.matrix(tuple(tool.quat))[:, 2]
    tip = np.array(tool.pos) + (robot.fingertips + pen.size[2]) * forward
    looks = {"contype": 0, "conaffinity": 0, "mass": 0}
    tool.parent.add_geom(
        scene.default,  # not the arm's own style, which may name a material
        type=mujoco.mjtGeom.mjGEOM_CAPSULE,
        fromto=[*(tip - 0.12 * forward), *(tip - pen.size[0] / 2 * forward)],
        size=(pen.size[0] / 2, 0, 0),
        rgba=(0.2, 0.2, 0.22, 1),
        **looks,
    )
    tool.parent.add_site(name=PEN, pos=tip, size=[pen.size[0] / 4] * 3, rgba=ink)
    for number in range(DOTS):
        # "mocap" is MuJoCo's word for something that the program puts in its place.
        dot = scene.worldbody.add_body(name=f"{INK}{number}", mocap=True, pos=UNUSED)
        dot.add_geom(
            type=mujoco.mjtGeom.mjGEOM_CYLINDER,
            size=(DOT / 2, 0.0002, 0),
            rgba=ink,
            **looks,
        )


def _let_the_arm_turn_on_its_base(scene: mujoco.MjSpec) -> None:
    """Models often draw two parts inside each other where a joint connects them.

    MuJoCo ignores that between parts that can move, but not beside a base that can't. There it
    would press the two apart, and the friction would hold the arm.
    """
    base: list[str] = [scene.worldbody.name]
    first: list[str] = []
    for number, body in enumerate(scene.bodies):  # each one comes after what carries it
        body.name = body.name or f"part {number}"
        if body.name in (*base, TABLE) or body.name.startswith(OBJECT):
            continue
        if body.parent.name in (base if body.joints else first):
            first.append(body.name)
        elif body.parent.name in base:
            base.append(body.name)
    for fixed, turns in itertools.product(base, first):
        scene.add_exclude(bodyname1=fixed, bodyname2=turns)


def _add_motors(scene: mujoco.MjSpec, robot: Robot) -> None:
    """Make sure that every joint has a motor that holds a position, as a servo does.

    A URDF file never says what drives a joint, and some models have motors that take a force. Gears
    make a servo's joint stiff and sluggish, which is what `armature` stands for. A servo also
    pushes back against gravity until it is in place, so the arm's own weight is taken off.
    """
    joints = (*robot.joints, robot.gripper)
    missing = set(joints)
    # Nothing else on the table has a motor, so these are the arm's, in the same order.
    for number, (motor, moves_gripper) in enumerate(
        zip(list(scene.actuators), _moves_gripper(robot), strict=True)
    ):
        joint = robot.gripper if moves_gripper else motor.target
        holds_position = motor.biastype == mujoco.mjtBias.mjBIAS_AFFINE and (
            motor.gainprm[0] * motor.biasprm[1] < 0
            if moves_gripper  # often through a tendon, and told a number from 0 to 255
            else motor.trntype == mujoco.mjtTrn.mjTRN_JOINT
            and motor.biasprm[1] == -motor.gainprm[0] != 0
        )
        if holds_position and joint in missing:
            missing.remove(joint)
            motor.name = joint
            if moves_gripper:
                _strengthen(motor, robot, number)
        else:
            scene.delete(motor)
    if not missing:
        return
    for name in joints:
        if name not in missing:
            continue
        joint = scene.joint(name)
        slides = joint.type == mujoco.mjtJoint.mjJNT_SLIDE
        gears, stiffness = (0.1, 1000.0) if slides else (0.01, 100.0)
        joint.armature = max(joint.armature, gears)
        motor = scene.add_actuator(name=name, target=name, trntype=mujoco.mjtTrn.mjTRN_JOINT)
        motor.set_to_position(kp=stiffness, dampratio=1)
        if name == robot.gripper:
            strength = GRIP_FORCE * (1 if slides else _finger_length(robot))
            motor.forcelimited, motor.forcerange = True, (-strength, strength)
    for body in scene.bodies:
        if body.name != "world" and not body.name.startswith(OBJECT):
            body.gravcomp = 1


def _strengthen(motor: mujoco.MjsActuator, robot: Robot, number: int) -> None:
    """Some models have a hand that can hardly hold a cube. Its real one is much stronger."""
    ajar = CUBE / robot.profile.gripper.max_opening
    lengths = [motor_lengths(robot, robot.model, opening)[number] for opening in (0, ajar)]
    pulled = abs(lengths[1] - lengths[0])
    moved = abs(robot.finger(ajar) - robot.finger(0))
    if robot.model.joint(robot.gripper).type != mujoco.mjtJoint.mjJNT_SLIDE:
        moved *= _finger_length(robot)
    # Its own force, times how much further it moves than the finger.
    force = abs(motor.biasprm[1]) * pulled * pulled / moved
    if force < GRIP_FORCE:
        more = GRIP_FORCE / force
        motor.gainprm[0] *= more
        motor.biasprm[:2] *= more
        motor.biasprm[2] *= math.sqrt(more)  # so that it still doesn't overshoot


def _moves_gripper(robot: Robot) -> list[bool]:
    """Which of the motors in the arm's model open and close its gripper."""
    closed, opened = (motor_lengths(robot, robot.model, opening) for opening in (0, 1))
    moves: list[bool] = (abs(opened - closed) > 1e-6).tolist()
    return moves


def motor_lengths(robot: Robot, model: mujoco.MjModel, opening: float) -> Array:
    """What each motor of a model measures when the arm is at home: an angle, or a length."""
    data, arm = mujoco.MjData(model), robot.model
    for i, place in enumerate(robot.qpos(robot.home, opening)):
        data.joint(arm.joint(i).name).qpos = place
    mujoco.mj_fwdPosition(model, data)
    lengths: Array = data.actuator_length
    return lengths


def _finger_length(robot: Robot) -> float:
    data = _at_home(robot)
    axis = data.joint(robot.gripper).xanchor
    return float(np.linalg.norm(data.site(TOOL).xpos - axis))


def _at_home(robot: Robot) -> mujoco.MjData:
    data = mujoco.MjData(robot.model)
    data.qpos[:] = robot.qpos(robot.home, 0)
    mujoco.mj_kinematics(robot.model, data)
    return data


def _add_cameras(scene: mujoco.MjSpec, robot: Robot, area: Area) -> None:
    table = _corners(area)
    size = scene.visual.global_
    size.offwidth, size.offheight = MAX_WIDTH, MAX_HEIGHT
    for camera in robot.profile.cameras:
        # A camera on the wrist would need its place on the hand, which a profile doesn't say yet.
        if camera.mount == "fixed":
            shape = camera.min_width / camera.min_height
            _add_camera(scene, CAMERA + camera.role, table, 0, CAMERA_ANGLE, CAMERA_VIEW, shape)
    arm = _at_home(robot).geom_xpos
    points = np.vstack([arm, table * SHOW_PART])
    _add_camera(scene, SHOW, points, SHOW_SIDE, SHOW_ANGLE, SHOW_VIEW, 4 / 3)


def _add_camera(
    scene: mujoco.MjSpec,
    name: str,
    points: Array,
    side: float,
    angle: float,
    view: float,
    shape: float,
) -> None:
    position, rotation = _stand(points, side, angle, view, shape)
    scene.worldbody.add_camera(
        name=name, pos=position, quat=frames.quaternion(rotation), fovy=math.degrees(view)
    )


def _stand(
    points: Array, side: float, angle: float, view: float, shape: float
) -> tuple[Array, Array]:
    """Where a camera in this direction is just far enough away to see all the points. MuJoCo's
    cameras look along their own -z, with +y up."""
    middle = (points.min(axis=0) + points.max(axis=0)) / 2
    back = np.array(
        [math.cos(angle) * math.cos(side), math.cos(angle) * math.sin(side), math.sin(angle)]
    )
    right = np.array([-math.sin(side), math.cos(side), 0])
    up = np.cross(back, right)
    away = points - middle
    tall = math.tan(view / 2) * 0.94  # so that nothing touches the edge of the picture
    wide = tall * shape
    distance = np.max(away @ back + np.maximum(abs(away @ right) / wide, abs(away @ up) / tall))
    return middle + distance * back, np.column_stack([right, up, back])
