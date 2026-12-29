"""Nothing unsafe may ever reach an arm, whatever is sent."""

import contextlib
import math
import sys
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from functools import partial
from itertools import combinations, count, product
from pathlib import Path
from types import FrameType
from typing import Any, cast

import mujoco
import numpy as np
import pytest
from hypothesis import settings
from hypothesis import strategies as st
from hypothesis.stateful import RuleBasedStateMachine, initialize, rule, run_state_machine_as_test
from numpy.typing import NDArray

from conftest import SKETCH
from ropaca.robot import TOOL, Robot
from ropaca.safety import Obstacles, SafetyLayer, SafetyStop, State, WrongState
from ropaca.schemas import FileError
from ropaca.sim import Simulation
from ropaca.types import TICK, Array, Before, JointTargets, RobotInfo, RobotState, StopMode, ignore
from test_robot import copy

# --- The judge ------------------------------------------------------------------------------------
#
# It only looks at what reached the arm, and works everything out by itself: the limits, where each
# part is and how far apart two parts are. It uses nothing of the safety layer's.

# From the sketch arm's profile.
LOW, HIGH = np.radians([[-150, -60, -90, -100, -170], [150, 100, 100, 120, 170]])
FASTEST = np.radians([120, 120, 120, 120, 180])  # in a second
HARDEST = FASTEST / 0.25  # a joint gets to its full speed in a quarter of a second
TOOL_FASTEST = 0.4
WORKSPACE = np.array([[0.04, -0.3, 0], [0.33, 0.3, 0.4]])
HOME = np.radians([0, 0, 0, 90, 0])
# The hand reaches forward close to the table, with one finger below the other.
LEANING = np.radians([0, 70, -35, -5, 90])

FOOT, TURRET, UPPER, LOWER, WRIST = "foot", "turret", "upper", "lower", "wrist"
HAND = ("hand", "left", "right")

# Parts that touch by design: those on both sides of a joint, and those of the hand.
JOINED = {(FOOT, TURRET), (TURRET, UPPER), (UPPER, LOWER), (LOWER, WRIST), (WRIST, "hand")}
JOINED |= set(combinations(HAND, 2))

# Closer than the first, two parts are always too close. Further apart than the second, never.
APART, FAR_APART = 0.001, 0.005
ABOVE_TABLE, HAND_ABOVE_TABLE = 0.010, 0.002
TINY = 2e-6  # metres. Both the judge and MuJoCo work out distances step by step


@dataclass
class Shape:
    """A box, a cylinder or a capsule, in many postures at once. Its long axis is the last one."""

    centre: Array  # postures x 3
    axes: Array  # postures x 3 axes x 3
    half: tuple[float, float, float]
    round: float = 0  # the radius of a cylinder
    ball: float = 0  # the radius of a capsule

    def nearest(self, points: Array, which: NDArray[np.int_]) -> Array:
        """The places in the shape that are nearest to some points, each in one of the postures."""
        centre, axes = self.centre[which], self.axes[which]
        local = np.einsum("nij,nj->ni", axes, points - centre)
        inside = np.clip(local, np.negative(self.half), self.half)
        if self.round:
            size = np.maximum(np.linalg.norm(local[:, :2], axis=1), 1e-12)
            inside[:, :2] = local[:, :2] * np.minimum(1, self.round / size)[:, None]
        out = local - inside
        size = np.maximum(np.linalg.norm(out, axis=1), 1e-12)
        inside += out * np.minimum(1, self.ball / size)[:, None]
        found: Array = centre + np.einsum("nij,ni->nj", axes, inside)
        return found

    def extent(self, directions: Array, which: NDArray[np.int_]) -> Array:
        """How far the shape reaches from its centre in some directions."""
        along = abs(np.einsum("nij,nj->ni", self.axes[which], directions))
        disc = self.round * np.sqrt(np.maximum(0, 1 - along[:, 2] ** 2))
        reach: Array = along @ np.array(self.half) + disc + self.ball
        return reach


def gap(a: Shape, b: Shape) -> Array:
    """The distance between two shapes in each posture. Never too much, but it may say less if it is
    over 20 mm, or under 1 mm."""
    found, which = np.zeros(len(a.centre)), np.arange(len(a.centre))
    points = before = b.centre
    for i in range(1000):
        # To and fro between the two leads to the points that are nearest to each other.
        there = a.nearest(points, which)
        back = b.nearest(there, which)
        most = np.linalg.norm(back - there, axis=1)
        # Seen from this direction, there is at least this much room between them.
        across = (back - there) / np.maximum(most, 1e-12)[:, None]
        least = ((b.centre - a.centre)[which] * across).sum(axis=1)
        least -= a.extent(across, which) + b.extent(across, which)
        found[which] = np.maximum(least, 0)
        unclear = (most - least > TINY / 2) & (least < 0.02) & (most > 0.001)
        # Some momentum, because the way along two parallel parts is long.
        points = (back + i / (i + 3) * (back - before))[unclear]
        which, before = which[unclear], back[unclear]
        if not len(which):
            return found
    raise AssertionError("The judge can't make up its mind.")


def drawing(joints: Array, gripper: Array) -> tuple[Array, dict[str, Shape]]:
    """The sketch arm in many postures at once: the place of its tool, and all its parts."""
    waist, shoulder, elbow, wrist, roll = joints.T
    zero, one = np.zeros_like(waist), np.ones_like(waist)
    out = np.stack([np.cos(waist), np.sin(waist), zero], axis=1)
    left = np.stack([-np.sin(waist), np.cos(waist), zero], axis=1)
    up = np.stack([zero, zero, one], axis=1)

    def lean(angle: Array) -> Array:
        """A direction in the arm's own plane, from straight up towards straight ahead."""
        direction: Array = np.cos(angle)[:, None] * up + np.sin(angle)[:, None] * out
        return direction

    def frame(along: Array, side: Array) -> Array:
        axes: Array = np.stack([side, np.cross(along, side), along], axis=1)
        return axes

    ahead = math.pi / 2
    first, second = lean(shoulder), lean(shoulder + elbow + ahead)
    third = lean(shoulder + elbow + wrist + ahead)
    a_shoulder = 0.1 * up
    an_elbow = a_shoulder + 0.13 * first
    a_wrist = an_elbow + 0.13 * second
    a_hand = a_wrist + 0.03 * third
    side = np.cos(roll)[:, None] * -left + np.sin(roll)[:, None] * np.cross(third, -left)
    hand, apart = frame(third, side), (0.003 + 0.03 * gripper)[:, None] * side
    finger = (0.003, 0.008, 0.024)
    return a_hand + 0.07 * third, {
        FOOT: Shape(0.02 * up, frame(up, out), (0, 0, 0.02), round=0.045),
        TURRET: Shape(0.0675 * up, frame(up, out), (0, 0, 0.0225), round=0.03),
        UPPER: Shape(a_shoulder + 0.065 * first, frame(first, left), (0, 0, 0.055), ball=0.014),
        LOWER: Shape(an_elbow + 0.0635 * second, frame(second, left), (0, 0, 0.0515), ball=0.012),
        WRIST: Shape(a_wrist + 0.009 * third, frame(third, left), (0, 0, 0.009), ball=0.011),
        "hand": Shape(a_hand + 0.012 * third, hand, (0.036, 0.011, 0.010)),
        "left": Shape(a_hand + 0.046 * third + apart, hand, finger),
        "right": Shape(a_hand + 0.046 * third - apart, hand, finger),
    }


def room(joints: Array, gripper: Array, apart: float = APART) -> Array:
    """How much further than it has to be each posture is from hitting something."""
    _, parts = drawing(joints, gripper)
    found = np.full(len(joints), np.inf)
    for name, part in parts.items():
        if name != FOOT:
            margin = HAND_ABOVE_TABLE if name in HAND else ABOVE_TABLE
            found = np.minimum(found, height(part) - margin + TINY)
    for a, b in combinations(parts, 2):
        if (a, b) not in JOINED:
            found = np.minimum(found, gap(parts[a], parts[b]) - apart + TINY)
    return found


def height(part: Shape) -> Array:
    """How far the lowest point of a part is above the table."""
    every = np.arange(len(part.centre))
    above: Array = part.centre[:, 2] - part.extent(np.tile([0.0, 0, 1], (len(every), 1)), every)
    return above


def allowed(
    joints: Array, gripper: Array, spare: float = 0, apart: float = APART
) -> NDArray[np.bool]:
    """Which postures the arm may be in, with some room to spare."""
    tool, _ = drawing(joints, gripper)
    low, high = WORKSPACE + np.array([[spare], [-spare]])
    fine: NDArray[np.bool] = (
        ((joints >= LOW) & (joints <= HIGH)).all(axis=1)
        & ((tool >= low - TINY) & (tool <= high + TINY)).all(axis=1)
        & ((gripper >= 0) & (gripper <= 1))
    )
    fine[fine] = room(joints[fine], gripper[fine], apart) >= spare
    return fine


def broken_rules(arm: "FakeArm", speed: float = 1) -> dict[str, int]:
    """Each rule that was broken, with the first command that did it."""
    here, step = arm.log[0][1], np.zeros(5)
    before, after, openings, steps, changes = [], [], [], [], []
    for name, there, opening in arm.log:
        if name == "write":
            before.append(here)
            after.append(there)
            openings.append(opening)
            changes.append(there - here - step)
            step = there - here
            steps.append(step)
        elif name != "read":
            step = np.zeros(5)  # after everything else it stands still
        here = there
    if not after:
        return {}
    joints, gripper = np.array(after), np.array(openings)
    tool, _ = drawing(joints, gripper)
    moved = np.linalg.norm(tool - drawing(np.array(before), gripper)[0], axis=1)
    rules = {  # a number that isn't one breaks all of them
        "joint speed": (abs(np.array(steps)) <= FASTEST * speed * TICK + 1e-9).all(axis=1),
        "acceleration": (abs(np.array(changes)) <= HARDEST * TICK**2 + 1e-9).all(axis=1),
        "tool speed": moved <= TOOL_FASTEST * speed * TICK + 1e-9,
        "posture": allowed(joints, gripper),
    }
    return {rule: int(np.argmin(kept)) for rule, kept in rules.items() if not kept.all()}


def some_postures(count: int, seed: int = 0, spare: float = 0) -> list[Array]:
    """Random postures that the arm may be in, whatever its gripper does."""
    joints = np.random.default_rng(seed).uniform(LOW, HIGH, (40 * count, 5))
    openings = [np.full(len(joints), x) for x in (0, 0.5, 1)]
    fine = np.all([allowed(joints, x, spare, FAR_APART) for x in openings], axis=0)
    return list(joints[fine][:count])


def bad_postures(count: int) -> list[Array]:
    """Random postures: in half of them the arm hits something, and half are far past its limits."""
    joints = np.random.default_rng(1).uniform(LOW, HIGH, (40 * count, 5))
    tool, _ = drawing(joints, np.zeros(len(joints)))
    inside = ((tool >= WORKSPACE[0]) & (tool <= WORKSPACE[1])).all(axis=1)
    hits = inside & (room(joints, np.zeros(len(joints))) < 0)
    return [*joints[hits][: count // 2], *(1.5 * joints[: count // 2])]


# --- A stand-in for an arm ------------------------------------------------------------------------


class FakeArm:
    """Does what it is told at once, and writes everything down."""

    def __init__(self) -> None:
        self.joints, self.gripper, self.time = HOME.copy(), 0.0, 0.0
        self.tick = TICK  # how far its clock goes on with every command
        self.sag = np.zeros(5)  # how far it hangs away from what it is told
        self.told = HOME.copy()
        self.log: list[tuple[str, Array, float]] = []
        self.modes: list[StopMode] = []
        self.broken: set[str] = set()  # calls that fail
        self.lies: dict[str, Any] = {}  # what it says instead of the truth
        self.meanwhile: dict[str, Callable[[], object]] = {}  # what else happens during a call

    def note(self, name: str) -> None:
        self.log.append((name, self.joints.copy(), self.gripper))
        self.meanwhile.pop(name, lambda: None)()
        if name in self.broken:
            raise OSError(f"no answer to {name}")

    def connect(self) -> RobotInfo:
        self.note("connect")
        return RobotInfo("a fake", simulated=True)

    def enable(self, before: Before = ignore) -> None:
        self.note("enable")

    def read(self) -> RobotState:
        self.note("read")
        return replace(RobotState(self.time, self.joints.copy(), self.gripper), **self.lies)

    def write(self, targets: JointTargets) -> None:
        self.told, self.gripper = targets.joints.copy(), targets.gripper
        self.stopping = targets.stopping
        self.joints = self.told + self.sag
        self.time += self.tick
        self.note("write")

    def stop(self, mode: StopMode) -> None:
        self.modes.append(mode)
        self.note("stop")

    def disconnect(self) -> None:
        self.note("disconnect")

    def push(self, joints: Array) -> None:
        """Someone moves it by hand."""
        self.joints = joints.copy()
        self.note("push")

    def count(self, name: str) -> int:
        return sum(call == name for call, _, _ in self.log)


class SoftArm(FakeArm):
    """Closer to a real one. It hangs down under its weight, follows late, and says late and only
    roughly where it is. Something can hold its joints, and what it says can freeze."""

    def __init__(
        self, robot: Robot, soft: float = 6, slow: float = 0.8, late: int = 2, noise: float = 0.1
    ) -> None:
        """At home, the joint that carries most hangs down by `soft` degrees. In every tick, a joint
        stays `slow` of the way behind. `late` is in ticks, and `noise` in degrees."""
        super().__init__()
        self.robot, self.slow, self.late, self.noise = robot, slow, late, np.radians(noise)
        self.scales = mujoco.MjData(robot.model)
        self.soft = np.radians(soft) / abs(self.weight(HOME)).max()
        self.chance = np.random.default_rng(0)
        self.held = np.zeros(5, dtype=bool)  # the joints that something holds
        self.frozen = False
        self.places = [HOME.copy()]
        self.orders: list[Array] = []  # everything that its motors were told, since a stop
        self.all_orders = [self.orders]
        self.openings: list[list[float]] = [[]]

    def weight(self, joints: Array) -> Array:
        """How hard its own weight pulls at each joint."""
        model, data, pull = self.robot.model, self.scales, np.zeros(self.robot.model.nv)
        data.qpos[:] = self.robot.qpos(joints, 0)
        mujoco.mj_kinematics(model, data)
        mujoco.mj_comPos(model, data)
        mujoco.mj_rne(model, data, 0, pull)
        return pull[:5]

    def note(self, name: str) -> None:
        if name not in ("read", "write"):
            self.places = [self.joints.copy()]
            self.orders = []
            self.all_orders.append(self.orders)
            self.openings.append([])
        super().note(name)

    def read(self) -> RobotState:
        place = self.places[max(0, len(self.places) - 1 - self.late)]
        self.lies["joints"] = place + self.chance.normal(0, 1, 5) * self.noise
        return super().read()

    def write(self, targets: JointTargets) -> None:
        self.told, self.gripper = targets.joints.copy(), targets.gripper
        self.stopping = targets.stopping
        self.orders.append(self.told)
        self.openings[-1].append(self.gripper)
        goes = (1 - self.slow) * (self.told - self.soft * self.weight(self.joints) - self.joints)
        self.joints = self.joints + np.where(self.held, 0, goes)
        if not self.frozen:
            self.places.append(self.joints.copy())
        self.time += self.tick
        self.note("write")

    def broken_rules(self, speed: float = 1) -> dict[str, int]:
        """The same rules for what its motors were told, wherever the arm really was."""
        told = FakeArm()
        told.push(HOME)
        for orders, openings in zip(self.all_orders, self.openings, strict=True):
            if orders:
                # The first one is a step already, from where the motors held the arm.
                most = HARDEST * TICK**2
                told.push(
                    orders[0] - np.clip(orders[min(1, len(orders) - 1)] - orders[0], -most, most)
                )
                for joints, gripper in zip(orders, openings, strict=True):
                    told.write(JointTargets(joints, gripper))
        return broken_rules(told, speed)


@pytest.fixture
def arm() -> FakeArm:
    return FakeArm()


@pytest.fixture
def said() -> list[str]:
    return []


@pytest.fixture
def layer(arm: FakeArm, sketch: Robot, said: list[str]) -> SafetyLayer:
    layer = SafetyLayer(arm, sketch, on_event=said.append)
    layer.connect()
    layer.enable()
    return layer


def rush(layer: SafetyLayer, arm: FakeArm, goal: Array, pace: float = 1, ticks: int = 150) -> None:
    """Ask for a movement to a posture at so many times the arm's full speed, whatever comes."""
    asked = arm.joints.copy()
    for _ in range(ticks):
        asked = asked + np.clip(goal - asked, -pace * FASTEST * TICK, pace * FASTEST * TICK)
        layer.send(JointTargets(asked, arm.gripper))


def keep_still(layer: SafetyLayer, ticks: int = 100) -> None:
    for _ in range(ticks):
        layer.send(JointTargets(HOME, 0))


# Every call there is.
CALLS: dict[str, Callable[[SafetyLayer], object]] = {
    "connect": SafetyLayer.connect,
    "enable": SafetyLayer.enable,
    "read": SafetyLayer.read,
    "send": lambda layer: layer.send(JointTargets(HOME, 0)),
    "stop": SafetyLayer.stop,
    "let go": lambda layer: layer.stop("release"),
    "fault": lambda layer: layer.fault("timeout", "It took too long."),
    "reset": SafetyLayer.reset,
    "disconnect": SafetyLayer.disconnect,
}


# --- Is the judge any good? -----------------------------------------------------------------------


def test_the_judge_knows_the_arm(sketch: Robot) -> None:
    scene = mujoco.MjSpec()
    scene.worldbody.add_geom(name="table", type=mujoco.mjtGeom.mjGEOM_PLANE, size=[1, 1, 1])
    sketch.add_to(scene)
    model = scene.compile()
    data = mujoco.MjData(model)
    names = [model.body(body).name.removeprefix("arm/") for body in model.geom_bodyid]

    joints = np.random.default_rng(0).uniform(LOW, HIGH, (300, 5))
    gripper = np.random.default_rng(1).uniform(0, 1, 300)
    tool, parts = drawing(joints, gripper)
    mine = {("world", name): height(part) for name, part in parts.items()}
    mine |= {(a, b): gap(parts[a], parts[b]) for a, b in combinations(parts, 2)}
    for i in range(300):
        data.qpos[:] = sketch.qpos(joints[i], gripper[i])
        mujoco.mj_kinematics(model, data)
        assert tool[i] == pytest.approx(data.site(TOOL).xpos, abs=1e-9)
        for a, b in combinations(range(model.ngeom), 2):
            distance = mujoco.mj_geomDistance(model, data, a, b, 1, None)
            if 0.001 < distance < 0.02:
                pair = names[a], names[b]
                assert mine[pair][i] == pytest.approx(distance, abs=TINY), pair


@pytest.mark.parametrize(
    ("start", "steps", "rule"),
    [
        ([0, 0, 0, 90, 0], [[0, 0, 0, 0, 0.27 * i] for i in range(1, 15)], "joint speed"),
        ([0, 0, 0, 90, 0], [[0, 0, 0, 0, 0.3]], "acceleration"),
        ([0, 0, 0, 90, 0], [[0, 0, 0, 0, 0.27 * i] for i in [*range(1, 14), 0]], "acceleration"),
        ([0, 0, 0, 0, 0], [[0.18 * i, 0, 0, 0, 0] for i in range(1, 13)], "tool speed"),
        ([0, 0, 0, 90, 169.9], [[0, 0, 0, 0, 0.2]], "posture"),
        ([79.95, 0, 0, 0, 0], [[0.1, 0, 0, 0, 0]], "posture"),  # the workspace
        ([0, 50, 10, 0, 0], [[0, 0, 0, 0, 0]], "posture"),  # the table
        ([0, 0, 80, 0, 0], [[0, 0, 0, 0, 0]], "posture"),  # the base
        ([0, 0, 0, 90, 0], [[0, 0, math.nan, 0, 0]], "posture"),
    ],
)
def test_the_judge_sees_what_is_wrong(
    arm: FakeArm, start: list[float], steps: list[list[float]], rule: str
) -> None:
    arm.push(np.radians(start))
    for step in steps:
        arm.write(JointTargets(arm.joints + np.radians(step), 0))
    if np.isfinite(arm.joints).all():
        assert set(broken_rules(arm)) == {rule}
    else:
        assert len(broken_rules(arm)) == 4


# --- Where the arm may be -------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("degrees", "why"),
    [
        ([0, 0, 0, 90, 0], None),
        ([0, 50, 10, 0, 0], "the hand would touch the table"),
        ([0, 80, -20, -60, 0], "the wrist would touch the table"),
        ([0, 0, 80, 0, 0], "the hand would touch the base"),
        ([0, 0, 40, 110, 0], "the hand would touch the upper"),
        ([0, 60, -40, -10, 0], "the tool would leave its workspace at the front"),
        ([0, -59, 0, 0, 0], "the tool would leave its workspace at the back"),
        ([80, 50, -40, 0, 0], "the tool would leave its workspace at the left"),
        ([-80, 50, -30, 10, 0], "the tool would leave its workspace at the right"),
        ([0, 0, -50, 0, 0], "the tool would leave its workspace at the top"),
        ([151, 0, 0, 90, 0], "the waist only goes from -150 to 150 degrees"),
        ([0, 0, 0, 90], "that isn't a posture of this arm"),
        ([0, 0, 0, 90, math.nan], "that isn't a posture of this arm"),
    ],
)
def test_why_the_arm_may_not_be_somewhere(
    sketch: Robot, layer: SafetyLayer, degrees: list[float], why: str | None
) -> None:
    assert Obstacles(sketch)(np.radians(degrees), 0) == why
    assert layer.obstacle(np.radians(degrees), 0) == why


def test_the_gripper_counts(sketch: Robot) -> None:
    obstacles = Obstacles(sketch)
    assert obstacles(HOME, 1.1) == "the gripper is open further than it may be"
    assert obstacles(HOME, -0.1) == "the gripper is closed further than it may be"
    assert obstacles(LEANING, 0) is None
    assert obstacles(LEANING, 1) == "the hand would touch the table"


def test_many_threads_can_ask_at_once(layer: SafetyLayer) -> None:
    postures = np.random.default_rng(6).uniform(LOW, HIGH, (300, 5))
    alone = [layer.obstacle(joints, 0) for joints in postures]
    with ThreadPoolExecutor(4) as pool:
        assert list(pool.map(partial(layer.obstacle, gripper=0), postures)) == alone


def test_it_agrees_with_the_judge(sketch: Robot) -> None:
    obstacles = Obstacles(sketch)
    chance = np.random.default_rng(2)
    joints, gripper = chance.uniform(LOW, HIGH, (4000, 5)), chance.uniform(0, 1, 4000)
    clearly = allowed(joints, gripper, spare=2 * TINY, apart=FAR_APART)
    barely = allowed(joints, gripper)
    answers = np.array([obstacles(*it) is None for it in zip(joints, gripper, strict=True)])
    assert 200 < answers.sum() < 3800
    assert not (answers & ~barely).any()
    assert not (clearly & ~answers).any()


def test_a_joint_that_is_a_degree_off_makes_nothing_touch(sketch: Robot) -> None:
    """That is why two parts may only come closer than usual right beside a joint."""
    obstacles, model, data = Obstacles(sketch), sketch.model, mujoco.MjData(sketch.model)
    shapes = {model.body(b).name.removeprefix("arm/"): i for i, b in enumerate(model.geom_bodyid)}
    chance = np.random.default_rng(4)
    joints = chance.uniform(LOW, HIGH, (20000, 5))
    joints = joints[[obstacles(each, 0) is None for each in joints]]
    _, parts = drawing(joints, np.zeros(len(joints)))
    close = 0
    for a, b in combinations(parts, 2):
        if (a, b) in JOINED:
            continue
        for posture in joints[gap(parts[a], parts[b]) < FAR_APART - TINY]:
            close += 1
            for off in np.radians(list(product((-1, 1), repeat=5))):
                data.qpos[:] = sketch.qpos(posture + off, 0)
                mujoco.mj_kinematics(model, data)
                assert mujoco.mj_geomDistance(model, data, shapes[a], shapes[b], 1, None) > 0
    assert close > 20


def test_two_boxes_can_be_too_close(tmp_path: Path) -> None:
    """MuJoCo's own routine for two boxes misses some of these."""
    box = ('type="cylinder" size="0.045 0.02"', 'type="box" size="0.045 0.045 0.02"')
    robot = Robot.load(copy(tmp_path, box, file="arm.xml"))
    obstacles, data = Obstacles(robot), mujoco.MjData(robot.model)
    bodies = [robot.model.body(body).name.removeprefix("arm/") for body in robot.model.geom_bodyid]
    chance, close = np.random.default_rng(3), 0
    for joints in chance.uniform(LOW, HIGH, (6000, 5)):
        data.qpos[:] = robot.qpos(joints, 1)
        mujoco.mj_kinematics(robot.model, data)
        distances = [
            mujoco.mj_geomDistance(
                robot.model, data, bodies.index(FOOT), bodies.index(part), 1, None
            )
            for part in HAND
        ]
        if 0 < min(distances) < APART:
            close += 1
            assert obstacles(joints, 1) is not None
    assert close > 20


@pytest.mark.parametrize(
    ("body", "part"),
    [
        ('<geom type="capsule" size="0.012" fromto="0 0.012 0 0 0.115 0"/>', "that `elbow` moves"),
        ('<geom type="cylinder" size="0.045 0.02" pos="0 0 0.02"/>', "The base"),
    ],
)
def test_a_part_without_a_shape(tmp_path: Path, body: str, part: str) -> None:
    weight = '<inertial pos="0 0 0" mass="1" diaginertia="1 1 1"/>'
    robot = Robot.load(copy(tmp_path, (body, weight), file="arm.xml"))
    with pytest.raises(FileError, match=f"{part} has no solid shape"):
        Obstacles(robot)


def test_a_part_that_is_only_there_to_look_at_still_counts(tmp_path: Path, sketch: Robot) -> None:
    foot = ('size="0.045 0.02"', 'size="0.045 0.02" contype="0" conaffinity="0"')
    robot = Robot.load(copy(tmp_path, foot, file="arm.xml"))
    assert Obstacles(robot)(np.radians([0, 0, 80, 0, 0]), 0) == "the hand would touch the base"


def test_a_home_pose_that_is_not_safe(tmp_path: Path) -> None:
    robot = Robot.load(copy(tmp_path, ("[-60, 100],", "[-60, 100], home_deg: 90,")))
    with pytest.raises(FileError, match=r"home pose isn't safe, because the .+ would touch"):
        Obstacles(robot)


def test_parts_that_are_always_close_are_meant_to_be(tmp_path: Path, arm: FakeArm) -> None:
    """This wheel turns with the upper arm, 2 mm above the foot, whatever the arm does."""
    upper = '<geom type="capsule" size="0.014" fromto="0 0 0.01 0 0 0.12"/>'
    wheel = '<geom type="cylinder" size="0.058" fromto="-0.005 0 0 0.005 0 0"/>'
    robot = Robot.load(copy(tmp_path, (upper, upper + wheel), file="arm.xml"))
    folded = str(Obstacles(robot)(np.radians([0, 0, 80, 0, 0]), 0))
    assert folded.startswith("the hand would touch")  # everything else still counts

    path = smoothly(partial(line, HOME, HOME + np.radians([30, 20, -10, 0, 40])))
    assert abs(follow(SafetyLayer(arm, robot), arm, path) - path).max() < 1e-12


def test_a_model_whose_style_names_a_material(tmp_path: Path) -> None:
    style = '<geom density="500" rgba="0.36 0.42 0.50 1"/>'
    paint = '<asset><material name="white"/></asset></mujoco>'
    changes = (style, style.replace("/>", ' material="white"/>')), ("</mujoco>", paint)
    robot = Robot.load(copy(tmp_path, *changes, file="arm.xml"))
    assert Obstacles(robot)(robot.home, 0) is None


def test_parts_that_the_model_says_can_never_touch(tmp_path: Path) -> None:
    rules = "".join(f'<exclude body1="{part}" body2="foot"/>' for part in HAND)
    change = ("<equality>", f"<contact>{rules}</contact><equality>")
    robot = Robot.load(copy(tmp_path, change, file="arm.xml"))
    folded = np.radians([0, 0, 80, 0, 0])
    assert Obstacles(robot)(folded, 0) != "the hand would touch the base"


# --- Nothing unsafe gets through ------------------------------------------------------------------

GARBAGE: list[Any] = [
    JointTargets(np.array([0, 0, 0, math.nan, 0]), 0),
    JointTargets(np.array([0, 0, 0, math.inf, 0]), 0),
    JointTargets(np.array([0, 0, 0, -math.inf, 0]), 0),
    JointTargets(np.array([0, 0, 0, 1e300, 0]), 0),
    JointTargets(HOME + 1, 0),
    JointTargets(HOME, math.nan),
    JointTargets(HOME, math.inf),
    JointTargets(HOME[:4], 0),
    JointTargets(np.append(HOME, 0), 0),
    JointTargets(HOME[None], 0),
    JointTargets(np.array([]), 0),
    JointTargets(cast(Array, "up"), 0),
    JointTargets(cast(Array, [[0], [0, 0], 0, 0, 0]), 0),
    JointTargets(HOME, cast(float, None)),
    JointTargets(cast(Array, None), 0),
    None,
]

# The largest jumps between two commands that the layer takes for a movement.
JUMP = 0.2 * FASTEST


class AnyCalls(RuleBasedStateMachine):
    """A program that calls anything at any time, and an arm that people push around."""

    def __init__(self, robot: Robot, postures: list[Array], arms: list[FakeArm]) -> None:
        """The arm may be in the first hundred postures, and not in the other hundred."""
        super().__init__()
        self.robot, self.postures, self.arm, self.arms = robot, postures, FakeArm(), arms
        arms.append(self.arm)

    @initialize(
        speed=st.sampled_from([1, 0.5, 0.1]),
        place=st.integers(0, 99),
        seed=st.integers(0, 2**32 - 1),
    )
    def begin(self, speed: float, place: int, seed: int) -> None:
        self.speed = speed
        self.arm.push(self.postures[place])
        self.layer = SafetyLayer(self.arm, self.robot, speed=speed)
        self.shake(seed, hold=5, ticks=60)

    def get_going(self) -> None:
        for state, call in (
            (State.fault, self.layer.reset),
            (State.disconnected, self.layer.connect),
            (State.ready, self.layer.enable),
        ):
            if self.layer.state is state:
                call()
        if self.layer.state is not State.running:
            self.asked = self.here = self.arm.joints

    def send(self, joints: Array, gripper: float) -> None:
        self.asked = joints
        # Nothing here is a reason to stop the arm.
        self.here = self.layer.send(JointTargets(joints, gripper)).joints

    @rule(
        goal=st.integers(0, 199),
        gripper=st.floats(-0.2, 1.2),
        pace=st.floats(0.1, 9),
        ticks=st.integers(10, 60),
    )
    def rush(self, goal: int, gripper: float, pace: float, ticks: int) -> None:
        """To any posture and at any speed."""
        self.get_going()
        there, fastest = self.postures[goal], pace * FASTEST * TICK
        for _ in range(ticks):
            self.send(self.asked + np.clip(there - self.asked, -fastest, fastest), gripper)

    @rule(seed=st.integers(0, 2**32 - 1), hold=st.integers(1, 9), ticks=st.integers(10, 60))
    def shake(self, seed: int, hold: int, ticks: int) -> None:
        """Random jumps, about as large as they can be."""
        self.get_going()
        chance = np.random.default_rng(seed)
        for tick in range(ticks):
            if tick % hold == 0:
                jump = chance.uniform(-1, 1, 5).round() * 0.99 * JUMP
                gripper = float(chance.integers(2))
            self.send(self.here + jump, gripper)

    @rule(which=st.sampled_from(range(len(GARBAGE))))
    def send_garbage(self, which: int) -> None:
        self.get_going()
        before = self.arm.count("write")
        with pytest.raises(SafetyStop):
            self.layer.send(GARBAGE[which])
        with pytest.raises(SafetyStop):
            self.layer.send(JointTargets(self.arm.joints, 0))
        assert self.arm.count("write") == before

    @rule(call=st.sampled_from(sorted(CALLS.keys() - {"send"})))
    def call(self, call: str) -> None:
        with contextlib.suppress(SafetyStop, WrongState):
            CALLS[call](self.layer)

    @rule(place=st.integers(0, 99), mode=st.sampled_from(["hold", "release"]))
    def push(self, place: int, mode: StopMode) -> None:
        self.layer.stop(mode)
        # Less than 3 degrees is no push: with its motors on, an arm goes back there by itself.
        if np.max(abs(self.postures[place] - self.arm.joints)) > 0.05:
            self.arm.push(self.postures[place])

    def teardown(self) -> None:
        assert broken_rules(self.arm, self.speed) == {}


def test_nothing_unsafe_gets_through(sketch: Robot) -> None:
    postures, arms = some_postures(100) + bad_postures(100), list[FakeArm]()
    run_state_machine_as_test(
        cast(Any, lambda: AnyCalls(sketch, postures, arms)),
        settings=settings(max_examples=40, stateful_step_count=10, deadline=None),
    )
    assert sum(arm.count("write") for arm in arms) >= 40 * 60


class AnyCallsToASoftArm(AnyCalls):
    """The same with an arm that hangs down and says late and roughly where it is. Now and then
    something holds one of its joints, or what it says freezes."""

    @initialize(
        speed=st.sampled_from([1, 0.5, 0.1]),
        place=st.integers(0, 99),
        seed=st.integers(0, 2**32 - 1),
        soft=st.floats(0, 12),
        slow=st.floats(0, 0.9),
        late=st.integers(0, 5),
        noise=st.sampled_from([0, 0.1, 1]),
    )
    def begin(
        self, speed: float, place: int, seed: int, soft: float, slow: float, late: int, noise: float
    ) -> None:
        self.arm = self.soft_arm = SoftArm(self.robot, soft, slow, late, noise)
        self.arms.append(self.arm)
        super().begin(speed, place, seed)

    def get_going(self) -> None:
        self.asked = self.here = self.arm.joints
        with contextlib.suppress(SafetyStop):  # it may have been stopped where it can't start
            super().get_going()

    def send(self, joints: Array, gripper: float) -> None:
        self.asked = joints
        with contextlib.suppress(SafetyStop, WrongState):
            self.here = self.layer.send(JointTargets(joints, gripper)).joints

    @rule(ticks=st.integers(20, 120))
    def stand_still(self, ticks: int) -> None:
        self.get_going()
        for _ in range(ticks):
            self.send(self.here, 0)

    @rule(joint=st.integers(0, 4), held=st.booleans())
    def hold(self, joint: int, held: bool) -> None:
        self.soft_arm.held[joint] = held

    @rule(frozen=st.booleans())
    def freeze(self, frozen: bool) -> None:
        self.soft_arm.frozen = frozen

    @rule(which=st.sampled_from(range(len(GARBAGE))))
    def send_garbage(self, which: int) -> None:
        self.get_going()
        before = self.arm.count("write")
        with pytest.raises((SafetyStop, WrongState)):
            self.layer.send(GARBAGE[which])
        assert self.arm.count("write") == before

    def teardown(self) -> None:
        assert self.soft_arm.broken_rules(self.speed) == {}


def test_nothing_unsafe_gets_through_to_an_arm_that_hangs_down(sketch: Robot) -> None:
    """All limits hold for what the motors are told, whatever the arm makes ropaca believe."""
    postures, arms = some_postures(100) + bad_postures(100), list[FakeArm]()
    run_state_machine_as_test(
        cast(Any, lambda: AnyCallsToASoftArm(sketch, postures, arms)),
        settings=settings(max_examples=40, stateful_step_count=10, deadline=None),
    )
    assert sum(arm.count("write") for arm in arms) >= 40 * 60


@pytest.mark.parametrize("speed", [1, 0.3])
def test_every_command_says_how_the_arm_comes_to_rest(sketch: Robot, speed: float) -> None:
    """Some arms carry that out by themselves if they hear nothing more."""
    chance, longest = np.random.default_rng(3), 0
    for start in some_postures(10):
        arm = FakeArm()
        arm.push(start)
        layer = SafetyLayer(arm, sketch, speed=speed)
        layer.connect()
        layer.enable()
        for tick in range(60):
            if tick % 7 == 0:
                jump = chance.uniform(-1, 1, 5).round() * 0.99 * JUMP
            layer.send(JointTargets(arm.joints + jump, 0))
            assert arm.stopping is not None
            alone = FakeArm()
            alone.log = arm.log.copy()
            for joints in (*arm.stopping, arm.stopping[-1]):  # the last one twice: it stands still
                alone.write(JointTargets(joints, 0))
            assert broken_rules(alone, speed) == {}
            longest = max(longest, len(arm.stopping))
    assert longest > 6 * speed  # or this has shown nothing


@pytest.mark.parametrize(("speed", "pace"), [(1, 1), (1, 9), (0.3, 1)])
@pytest.mark.parametrize(
    ("start", "goal", "why"),
    [
        ([0, 0, 0, 90, 0], [0, 100, 0, 90, 0], "the hand would touch the table"),
        ([0, 20, -20, 60, 0], [0, 90, 100, 60, 0], "the hand would touch the table"),
        ([0, 0, 0, 90, 0], [0, 0, 100, 0, 0], "the hand would touch the base"),
        ([0, 0, 0, 90, 0], [0, 0, 0, 90, 900], "the roll only goes from -170 to 170 degrees"),
        ([0, 0, 0, 90, 0], [0, 90, -90, 0, 0], "leave its workspace at the front"),
        ([0, 0, 0, 0, 0], [150, 0, 0, 0, 0], "leave its workspace at the back"),
        ([0, 0, 0, 90, 0], [0, 0, -90, 0, 0], "leave its workspace at the top"),
    ],
)
def test_driving_into_things(
    sketch: Robot, start: list[float], goal: list[float], why: str, pace: float, speed: float
) -> None:
    arm, said = FakeArm(), list[str]()
    arm.joints = np.radians(start)
    layer = SafetyLayer(arm, sketch, speed=speed, on_event=said.append)
    layer.connect()
    layer.enable()
    rush(layer, arm, np.radians(goal), pace, ticks=round(80 / speed))
    assert broken_rules(arm, speed) == {}
    assert any(why in sentence for sentence in said), said
    # It got there and didn't stop long before.
    end = arm.joints[None], np.array([arm.gripper])
    assert not allowed(*end, spare=0.006).all() or np.isclose(arm.joints, HIGH).any()


def test_an_opening_gripper_does_not_hit_the_table(layer: SafetyLayer, arm: FakeArm) -> None:
    layer.stop("release")
    arm.push(LEANING)
    layer.enable()
    for _ in range(100):
        layer.send(JointTargets(LEANING, 1))
    assert broken_rules(arm) == {}
    assert 0 < arm.gripper < 1


def test_nobody_else_can_change_the_limits(arm: FakeArm) -> None:
    robot = Robot.load(SKETCH)
    layer = SafetyLayer(arm, robot)
    layer.connect()
    layer.enable()
    for shared in (robot.limits, robot.max_speed, robot.max_accel):
        shared *= 2
    rush(layer, arm, np.radians([0, 0, 0, 90, 300]))
    sent = layer.send(JointTargets(arm.joints, 0))
    sent.joints.setflags(write=True)
    sent.joints[0] += 1
    layer.send(JointTargets(arm.joints, 0))
    assert broken_rules(arm) == {}


# --- Everything else gets through unchanged -------------------------------------------------------


def smoothly(path: Callable[[Array], Array], speed: float = 1) -> Array:
    """One posture for every tick, along a path and as fast as the arm's limits let it be.

    `path` turns shares of the way into postures.
    """

    def smooth(ticks: int) -> Array:
        way = np.linspace(0, 1, ticks + 1)
        return path(way**3 * (10 - 15 * way + 6 * way**2))

    # If it took one second, with a thousand ticks.
    joints = smooth(1000)
    tool, _ = drawing(joints, np.zeros(1001))
    seconds = max(
        (abs(np.diff(joints, axis=0)) * 1000 / FASTEST / speed).max(),
        (abs(np.diff(joints, n=2, axis=0)) * 1000**2 / HARDEST).max() ** 0.5,
        np.linalg.norm(np.diff(tool, axis=0), axis=1).max() * 1000 / TOOL_FASTEST / speed,
    )
    return smooth(math.ceil(1.01 * seconds / TICK))


def line(start: Array, goal: Array, way: Array) -> Array:
    postures: Array = start + way[:, None] * (goal - start)
    return postures


def follow(layer: SafetyLayer, arm: FakeArm, path: Array) -> Array:
    """Start at the beginning of a path, and return what was made of it."""
    if layer.state is State.disconnected:
        layer.connect()
    layer.stop("release")
    arm.push(path[0])
    layer.enable()
    return np.array([layer.send(JointTargets(joints, 0)).joints for joints in path])


@pytest.mark.parametrize("speed", [1, 0.5])
@pytest.mark.parametrize("x", [0.1, 0.16, 0.22])
def test_straight_down_to_the_table_and_up_again(
    sketch: Robot, arm: FakeArm, x: float, speed: float
) -> None:
    def straight_down(way: Array) -> Array:
        # The tool points down all the time. The wrist is 0.1 above it, as far as the shoulder is
        # above the table.
        z = 0.12 + (0.005 - 0.12) * way
        direction, bend = np.arctan2(x, z), np.arccos(np.hypot(x, z) / 2 / 0.13)
        shoulder, elbow = direction - bend, 2 * bend - math.pi / 2
        return np.stack([0 * z, shoulder, elbow, math.pi / 2 - shoulder - elbow, 0 * z], axis=1)

    down = smoothly(straight_down, speed)
    path = np.concatenate([down, down[-2::-1]])
    sent = follow(SafetyLayer(arm, sketch, speed=speed), arm, path)
    assert abs(sent - path).max() < 1e-12
    assert broken_rules(arm, speed) == {}
    assert drawing(sent, np.zeros(len(sent)))[0][:, 2].min() == pytest.approx(0.005)


def test_smooth_movements_are_left_alone(sketch: Robot, arm: FakeArm) -> None:
    layer, followed = SafetyLayer(arm, sketch), 0
    postures = some_postures(80, seed=4, spare=0.002)
    for start, goal in zip(postures[::2], postures[1::2], strict=True):
        path = smoothly(partial(line, start, goal))
        if allowed(path, np.zeros(len(path)), spare=0.002).all():
            assert abs(follow(layer, arm, path) - path).max() < 1e-12
            followed += 1
    assert followed > 10
    assert broken_rules(arm) == {}


@pytest.mark.parametrize(("speed", "seconds"), [(1, 0.8), (0.25, 3.2)])
def test_the_gripper_moves_at_its_own_pace(
    sketch: Robot, arm: FakeArm, speed: float, seconds: float
) -> None:
    layer = SafetyLayer(arm, sketch, speed=speed)
    layer.connect()
    layer.enable()
    ticks = 0
    while arm.gripper < 1:
        layer.send(JointTargets(HOME, 1))
        ticks += 1
    assert ticks * TICK == pytest.approx(seconds, abs=2 * TICK)


def test_noise_in_a_reading_is_no_movement(layer: SafetyLayer, arm: FakeArm) -> None:
    here = layer.read()
    arm.joints += 0.002
    sent = layer.send(JointTargets(here.joints, here.gripper))
    assert sent.joints == pytest.approx(here.joints, abs=1e-12)


def test_an_opening_that_is_a_little_off(layer: SafetyLayer, arm: FakeArm, said: list[str]) -> None:
    arm.gripper = -0.01
    here = layer.read()
    assert here.gripper == 0
    layer.send(JointTargets(here.joints, here.gripper))
    assert not said


def test_a_gripper_that_someone_opened_too_wide(arm: FakeArm, sketch: Robot) -> None:
    """Its fingers would snap back as soon as their motor is on."""
    arm.gripper = 1.8
    layer = SafetyLayer(arm, sketch)
    layer.connect()
    with pytest.raises(SafetyStop, match="because the gripper is open further than it may be"):
        layer.enable()
    assert not arm.count("enable")
    arm.gripper = 1.02
    layer.enable()


# --- States ---------------------------------------------------------------------------------------

OFF, READY, ON, RUNS, HOLDS, FAULT = (
    State.disconnected,
    State.ready,
    State.enabled,
    State.running,
    State.holding,
    State.fault,
)
# For each state, what each call leads to, in the same order as above. None means it is refused.
NEXT: dict[State, list[State | None]] = {
    OFF: [READY, None, None, None, OFF, OFF, FAULT, None, OFF],
    READY: [None, ON, READY, None, READY, READY, FAULT, None, OFF],
    ON: [None, None, ON, RUNS, HOLDS, READY, FAULT, None, OFF],
    RUNS: [None, None, RUNS, RUNS, HOLDS, READY, FAULT, None, OFF],
    HOLDS: [None, None, HOLDS, RUNS, HOLDS, READY, FAULT, None, OFF],
    FAULT: [None, None, FAULT, None, FAULT, FAULT, FAULT, READY, FAULT],
}


@pytest.mark.parametrize(
    ("state", "call", "after"),
    [
        (state, call, after)
        for state, row in NEXT.items()
        for call, after in zip(CALLS, row, strict=True)
    ],
)
def test_every_call_in_every_state(
    arm: FakeArm, sketch: Robot, state: State, call: str, after: State | None
) -> None:
    layer = SafetyLayer(arm, sketch)
    ways = {OFF: 0, READY: 1, ON: 2, RUNS: 3, HOLDS: 4, FAULT: 4}
    for before in ["connect", "enable", "send", "fault" if state is FAULT else "stop"][
        : ways[state]
    ]:
        CALLS[before](layer)
    assert layer.state is state

    if after:
        CALLS[call](layer)
        assert layer.state is after
        return
    already = len(arm.log)
    with pytest.raises((SafetyStop, WrongState)) as refused:
        CALLS[call](layer)
    assert layer.state is state
    assert len(arm.log) == already
    if state is FAULT:
        assert str(refused.value) == "The arm was stopped. It took too long."
    else:  # it says what the state is, and what to do
        assert str(refused.value).startswith(f"The arm is {state}. ")


def test_a_fault_before_connecting(arm: FakeArm, sketch: Robot) -> None:
    layer = SafetyLayer(arm, sketch)
    layer.fault("timeout", "It took too long.")
    with pytest.raises(SafetyStop, match=r"The arm isn't connected\. It took too long"):
        layer.connect()
    assert not arm.log
    layer.reset()
    layer.connect()
    assert layer.state is State.ready


@pytest.mark.parametrize("speed", [0, -1, 1.01, math.nan])
def test_the_speed_is_a_share(arm: FakeArm, sketch: Robot, speed: float) -> None:
    with pytest.raises(ValueError, match="above 0 and at most 1"):
        SafetyLayer(arm, sketch, speed=speed)


@pytest.mark.parametrize(
    ("degrees", "why"),
    [
        ([0, 50, 10, 0, 0], "the hand would touch the table"),
        ([0, -59, 0, 0, 0], "the tool would leave its workspace at the back"),
        ([0, 0, 0, 90, 171], "the roll only goes from -170 to 170 degrees"),
    ],
)
def test_the_motors_stay_off_in_a_bad_place(
    arm: FakeArm, sketch: Robot, said: list[str], degrees: list[float], why: str
) -> None:
    arm.joints = np.radians(degrees)
    layer = SafetyLayer(arm, sketch, on_event=said.append)
    layer.connect()
    with pytest.raises(SafetyStop, match=f"because {why}. Move it by hand, close to its home"):
        layer.enable()
    assert len(said) == 1
    assert not arm.count("enable")
    arm.push(HOME)
    layer.enable()
    assert layer.state is State.enabled


@pytest.mark.parametrize("fault", [False, True])
def test_a_stop_does_not_switch_the_motors_on(arm: FakeArm, sketch: Robot, fault: bool) -> None:
    layer = SafetyLayer(arm, sketch)
    layer.connect()
    if fault:
        layer.fault("timeout", "It took too long.")
    layer.stop()
    assert not arm.modes
    layer.stop("release")  # which can do no harm
    layer.stop()
    assert arm.modes == ["release"]


def test_it_starts_from_where_the_arm_is(layer: SafetyLayer, arm: FakeArm) -> None:
    rush(layer, arm, np.radians([40, 0, 0, 90, 0]), ticks=50)
    layer.stop("release")
    arm.push(np.radians([-40, 0, 0, 90, 0]))
    layer.enable()
    assert np.degrees(layer.send(JointTargets(arm.joints, 0)).joints[0]) == pytest.approx(-40)
    layer.stop()
    arm.push(np.radians([20, 0, 0, 90, 0]))  # by someone who is stronger than the motors
    assert np.degrees(layer.send(JointTargets(arm.joints, 0)).joints[0]) == pytest.approx(20)
    layer.stop()
    arm.push(np.radians([0, 50, 10, 0, 0]))
    with pytest.raises(SafetyStop, match="because the hand would touch the table"):
        layer.send(JointTargets(arm.joints, 0))
    assert layer.state is State.fault


def test_a_stop_and_going_on_does_not_let_the_arm_sink(layer: SafetyLayer, arm: FakeArm) -> None:
    for _ in range(50):
        layer.send(JointTargets(HOME, 0))
        layer.stop()
        arm.push(HOME + np.array([0, 0.02, 0, 0, 0]))  # it hangs a little below its command
    assert layer.send(JointTargets(HOME, 0)).joints == pytest.approx(HOME, abs=1e-12)


def switched_on(arm: FakeArm, robot: Robot) -> SafetyLayer:
    layer = SafetyLayer(arm, robot)
    layer.connect()
    layer.enable()
    return layer


def test_an_arm_that_hangs_down_still_gets_there(layer: SafetyLayer, arm: FakeArm) -> None:
    arm.sag = np.radians([0, 6, -4, 1, 0])
    there = np.radians([20, 40, 0, 90, 0])
    rush(layer, arm, HOME)
    for joints in np.linspace(HOME, there, 60):
        layer.send(JointTargets(joints, 0))
    # On the way it uses what it learned at home, so that it doesn't come down too low.
    assert np.degrees(arm.joints) == pytest.approx(np.degrees(there), abs=0.3)
    sent = [layer.send(JointTargets(there, 0)).joints for _ in range(100)]
    assert np.degrees(arm.joints) == pytest.approx(np.degrees(there), abs=0.05)
    assert sent[-1] == pytest.approx(there)  # nobody else has to know
    layer.stop()
    for _ in range(20):  # it goes back there without a jump
        layer.send(JointTargets(there, 0))
    assert np.degrees(arm.joints) == pytest.approx(np.degrees(there), abs=0.05)


def test_the_edge_of_its_space_is_no_dead_end_for_an_arm_that_hangs_down(sketch: Robot) -> None:
    """The arm passes right below the top. There is no room there for telling its motors more."""
    start = np.radians([-65, 33.85, -74, -50.1, -38.75])
    goal = np.radians([-23.1, -27.35, 27.15, 24.45, 50.66])
    arm = SoftArm(sketch, soft=4)
    arm.push(start)
    layer = switched_on(arm, sketch)
    for joints in [start] * 60 + list(smoothly(partial(line, start, goal))) + [goal] * 60:
        layer.send(JointTargets(joints, 0))
    assert np.degrees(arm.joints) == pytest.approx(np.degrees(goal), abs=0.5)
    assert arm.broken_rules() == {}


def test_an_arm_that_is_only_late_is_not_pushed(sketch: Robot) -> None:
    """On the way it is degrees behind. If that counted as hanging down, it would go too far."""
    arm = SoftArm(sketch, soft=0, slow=0.9, late=5, noise=0)
    layer, there = switched_on(arm, sketch), np.radians([60, 40, 0, 90, 0])
    behind, further = [], []
    for joints in smoothly(partial(line, HOME, there)):
        layer.send(JointTargets(joints, 0))
        behind.append(np.degrees(abs(arm.joints - joints)).max())
        further.append(np.degrees(abs(arm.told - joints)).max())
    assert max(behind) > 5
    assert max(further) < 0.1


def test_what_was_wrong_is_also_unlearned_at_the_edge_of_its_space(sketch: Robot) -> None:
    """Something held the shoulder back. Then it is gone, and the arm stands right below the top."""
    arm = SoftArm(sketch, soft=0, slow=0, late=0, noise=0)
    top = np.radians([0, 0, -44, 0, 0])  # the tool is 1 cm below the top of its workspace
    layer = switched_on(arm, sketch)
    away = np.radians([0, 0, 5, 0, 0])
    arm.push(HOME + away)
    arm.held[2] = True
    keep_still(layer, 200)
    assert np.degrees(abs(arm.told - HOME)).max() > 2
    arm.held[2] = False
    for joints in smoothly(partial(line, HOME, top)):
        layer.send(JointTargets(joints, 0))
    for _ in range(300):
        layer.send(JointTargets(top, 0))
    assert np.degrees(arm.joints) == pytest.approx(np.degrees(top), abs=0.1)
    assert arm.broken_rules() == {}


@pytest.mark.parametrize("joint", [1, 2, 3])
def test_a_joint_that_is_held_is_not_pushed_harder_and_harder(sketch: Robot, joint: int) -> None:
    arm = SoftArm(sketch, soft=3)
    layer = switched_on(arm, sketch)
    keep_still(layer)
    arm.held[joint] = True
    ahead = HOME + np.radians(5) * (np.arange(5) == joint)
    pushed = []
    for joints in [*np.linspace(HOME, ahead, 50), *[ahead] * 500]:
        layer.send(JointTargets(joints, 0))
        pushed.append(np.degrees(abs(arm.told - joints)).max())
    assert max(pushed) <= 9 + 1e-9
    assert arm.broken_rules() == {}
    # Everything else goes on without that joint, and then the arm is stopped.
    further, before = ahead + np.radians(60) * (np.arange(5) == joint) * (-1) ** joint, arm.time

    def go_on() -> None:
        for joints in np.linspace(ahead, further, 150):
            sent = layer.send(JointTargets(joints, 0))
            assert np.degrees(abs(arm.told - sent.joints)).max() <= 9 + 1e-9

    with pytest.raises(SafetyStop, match="degrees away from where"):
        go_on()
    assert arm.time - before < 2
    assert arm.modes == ["hold"]
    assert arm.broken_rules() == {}


def test_a_reading_that_freezes_on_the_way(sketch: Robot) -> None:
    arm = SoftArm(sketch, soft=3)
    layer = switched_on(arm, sketch)
    keep_still(layer)
    arm.frozen = True
    with pytest.raises(SafetyStop, match="degrees away from where"):
        rush(layer, arm, HOME + np.radians([60, 0, 0, 0, 0]), pace=0.3)
    assert arm.broken_rules() == {}


@pytest.mark.parametrize("degrees", [-5, 5])
def test_a_wrong_reading_does_not_push_the_hand_into_the_table(
    sketch: Robot, arm: FakeArm, degrees: float
) -> None:
    arm.joints = LEANING.copy()
    layer = switched_on(arm, sketch)
    layer.send(JointTargets(LEANING, 0))
    arm.lies = {"joints": LEANING + np.radians([0, degrees, 0, 0, 0])}
    for _ in range(300):
        layer.send(JointTargets(LEANING, 0))
    assert broken_rules(arm) == {}
    # It is off by as much as the correction may be, or as there is room.
    assert 0 < np.degrees(abs(arm.joints - LEANING)).max() <= 9 + 1e-9


@pytest.mark.parametrize(("slow", "late", "noise"), [(0.8, 2, 0.1), (0.9, 5, 0.3), (0, 5, 0.3)])
def test_late_and_rough_readings_do_not_make_it_swing(
    sketch: Robot, slow: float, late: int, noise: float
) -> None:
    arm = SoftArm(sketch, 3, slow, late, noise)
    layer, there = switched_on(arm, sketch), np.radians([20, 40, 0, 90, 0])
    keep_still(layer)
    for joints in smoothly(partial(line, HOME, there)):
        layer.send(JointTargets(joints, 0))
    places = []
    for _ in range(400):
        layer.send(JointTargets(there, 0))
        places.append(np.degrees(arm.joints - there))
    assert abs(np.array(places[200:])).max() < 0.5
    assert arm.broken_rules() == {}


def test_after_a_stop_the_motors_go_on_from_where_the_arm_is(sketch: Robot) -> None:
    arm = SoftArm(sketch, soft=6)
    layer = switched_on(arm, sketch)
    keep_still(layer)
    layer.stop()
    here = arm.joints.copy()
    layer.send(JointTargets(HOME, 0))
    assert np.degrees(arm.told) == pytest.approx(np.degrees(here), abs=0.8)


def test_it_only_pushes_so_far(layer: SafetyLayer, arm: FakeArm) -> None:
    """Something soft holds the elbow back, and the wrist is at the end of its range."""
    end = np.radians([0, 0, 0, 120, 0])
    for joints in np.linspace(HOME, end, 60):
        layer.send(JointTargets(joints, 0))
    arm.lies = {"joints": end - np.radians([0, 0, 8, 5, 0])}
    told = []
    for _ in range(200):
        layer.send(JointTargets(end, 0))
        told.append(np.degrees(arm.told))
    assert told[-1] == pytest.approx([0, 0, 9, 120, 0])
    steps = np.diff(told, axis=0) / TICK
    assert (abs(np.diff(steps, axis=0, prepend=0)) <= np.degrees(HARDEST) * TICK + 1e-6).all()


@pytest.mark.parametrize("mode", ["hold", "release"])
def test_what_it_learned_is_gone_once_someone_moves_it(
    layer: SafetyLayer, arm: FakeArm, mode: StopMode
) -> None:
    arm.sag = np.radians([0, 6, 0, 0, 0])
    keep_still(layer)
    layer.stop(mode)
    place = np.radians([40, 0, 0, 90, 0])
    arm.push(place)
    if mode == "release":
        layer.enable()
    layer.send(JointTargets(place, 0))
    assert arm.told == pytest.approx(place)


def test_a_guess_corrects_nothing(layer: SafetyLayer, arm: FakeArm) -> None:
    arm.lies = {"joints": HOME + np.radians([0, 5, 0, 0, 0]), "estimated": True}
    keep_still(layer)
    assert arm.told == pytest.approx(HOME)


def test_servos_that_say_nothing_are_told_what_the_arm_should_do(sketch: Robot) -> None:
    """Nobody knows how far such an arm hangs down, so nothing is added, still or on the way."""
    arm = SoftArm(sketch, soft=6)
    arm.lies = {"estimated": True}
    layer, there = switched_on(arm, sketch), np.radians([20, 40, 0, 90, 0])
    for joints in [HOME] * 100 + list(smoothly(partial(line, HOME, there))) + [there] * 100:
        sent = layer.send(JointTargets(joints, 0))
        assert arm.told == pytest.approx(sent.joints, abs=1e-12)


# --- Faults ---------------------------------------------------------------------------------------


@pytest.mark.parametrize("call", ["connect", "enable", "read", "send", "stop", "disconnect"])
def test_a_call_to_the_arm_that_fails(arm: FakeArm, sketch: Robot, call: str) -> None:
    broken = "write" if call == "send" else call
    layer = SafetyLayer(arm, sketch)
    arm.broken = {broken}
    before = {"connect": [], "enable": ["connect"], "stop": ["connect", "enable", "send"]}
    if call == "read":
        before["read"] = []  # `connect` reads for the first time
        call = "connect"
    for earlier in before.get(call, ["connect", "enable"]):
        CALLS[earlier](layer)
    if call == "stop":
        layer.stop()
    else:
        with pytest.raises(SafetyStop, match=f"no answer to {broken}. Check the arm"):
            CALLS[call](layer)
    assert layer.state is State.fault
    already = arm.count("write")
    with pytest.raises(SafetyStop, match=f"no answer to {broken}") as stopped:
        CALLS["send"](layer)
    assert stopped.value.code == "hardware_fault"
    assert arm.count("write") == already


@pytest.mark.parametrize(
    ("lies", "why"),
    [
        ({"joints": HOME * math.nan}, "It says it is where no arm can be"),
        ({"joints": HOME[:3]}, "It says it is where no arm can be"),
        ({"gripper": math.inf}, "It says it is where no arm can be"),
        ({"time": math.nan}, "It says it is where no arm can be"),
        ({"load": np.array([0, math.nan])}, "It says it is where no arm can be"),
        ({"problems": ("the elbow is hot", "a cable is loose")}, "the elbow is hot and a cable is"),
        ({"joints": None}, "Something unexpected happened"),
    ],
)
def test_a_reading_that_makes_no_sense(
    layer: SafetyLayer, arm: FakeArm, said: list[str], lies: dict[str, Any], why: str
) -> None:
    layer.send(JointTargets(HOME, 0))
    arm.lies = lies
    with contextlib.suppress(Exception):
        layer.send(JointTargets(HOME, 0))
    assert layer.state is State.fault
    assert arm.count("write") == 1
    assert arm.modes == ["hold"]
    assert len(said) == 1
    assert why in said[0]


@pytest.mark.parametrize("targets", GARBAGE)
def test_garbage_is_a_fault(layer: SafetyLayer, arm: FakeArm, targets: Any) -> None:
    with pytest.raises(SafetyStop, match="mistake in the program") as stopped:
        layer.send(targets)
    assert stopped.value.code == "collision_risk"
    assert layer.state is State.fault
    assert not arm.count("write")
    assert arm.modes == ["hold"]


def test_a_sudden_jump_is_a_fault(layer: SafetyLayer, arm: FakeArm) -> None:
    ahead = HOME + 0.99 * JUMP
    layer.send(JointTargets(ahead, 0))
    layer.send(JointTargets(ahead + 0.99 * JUMP, 0))
    with pytest.raises(SafetyStop, match="told to turn the roll by 40 degrees at once"):
        layer.send(JointTargets(ahead + 0.99 * JUMP + np.radians([0, 0, 0, 0, 40]), 0))
    assert broken_rules(arm) == {}


def test_going_on_from_what_was_really_sent_is_no_jump(layer: SafetyLayer, arm: FakeArm) -> None:
    rush(layer, arm, np.radians([0, 100, 0, 90, 0]))
    assert np.degrees(arm.joints[1]) < 60  # the table held it back
    layer.send(JointTargets(arm.joints, 0))


def test_a_joint_that_is_stuck(layer: SafetyLayer, arm: FakeArm) -> None:
    stuck = {"joints": HOME + np.radians([0, 0, 12, 0, 0])}
    layer.send(JointTargets(HOME, 0))
    arm.lies = stuck
    for _ in range(20):
        layer.send(JointTargets(HOME, 0))
    arm.lies = {}  # it came loose
    layer.send(JointTargets(HOME, 0))
    arm.lies = stuck
    before = arm.time
    with pytest.raises(SafetyStop, match="The elbow is 12 degrees away from where") as stopped:
        keep_still(layer)
    assert stopped.value.code == "hardware_fault"
    assert arm.time - before == pytest.approx(0.5, abs=0.05)


@pytest.mark.parametrize(
    "lies",
    [
        {"joints": HOME + np.radians([0, 0, 12, 0, 0]), "estimated": True},  # only a guess
        {"joints": HOME + np.radians([0, 5, 0, 0, 0])},  # it hangs a little
        {"gripper": 0.5},  # it holds something
    ],
)
def test_a_joint_that_is_not_stuck(layer: SafetyLayer, arm: FakeArm, lies: dict[str, Any]) -> None:
    layer.send(JointTargets(HOME, 0))
    arm.lies = lies
    keep_still(layer)


def test_an_arm_that_follows_late_is_not_stuck(layer: SafetyLayer, arm: FakeArm) -> None:
    sent = [HOME] * 5
    for degrees in np.linspace(0, 140, 80):
        arm.lies = {"joints": sent[-5]}  # where it was a tenth of a second ago
        sent.append(layer.send(JointTargets(np.radians([0, 0, 0, 90, degrees]), 0)).joints)
    assert np.degrees(sent[-1][4]) > 130


@pytest.mark.parametrize("tick", [0, 0.8 * TICK])
def test_old_readings_or_too_many_commands(layer: SafetyLayer, arm: FakeArm, tick: float) -> None:
    arm.tick = tick
    with pytest.raises(SafetyStop, match="clock runs behind the commands") as stopped:
        keep_still(layer)
    assert stopped.value.code == "hardware_fault"
    assert arm.count("write") < 60


def test_a_loop_may_catch_up_a_little(layer: SafetyLayer, arm: FakeArm) -> None:
    for _ in range(20):
        keep_still(layer, ticks=5)
        arm.time += 5 * TICK  # it comes late, and then sends five commands at once
        arm.tick = 0
        keep_still(layer, ticks=5)
        arm.tick = TICK


def test_only_the_first_cause_counts(layer: SafetyLayer, arm: FakeArm, said: list[str]) -> None:
    arm.broken = {"write", "read", "stop", "disconnect"}
    with pytest.raises(SafetyStop, match="no answer"):
        layer.send(JointTargets(HOME, 0))
    first = said[0]
    assert first.startswith("The arm doesn't react to a stop. Switch off its power now.")
    layer.fault("timeout", "It took too long.")
    for call in ("read", "send", "enable", "disconnect"):
        with pytest.raises(SafetyStop) as stopped:
            CALLS[call](layer)
        assert str(stopped.value) == first
        assert stopped.value.code == "hardware_fault"
    assert said == [first]


def test_only_a_reset_ends_a_fault(layer: SafetyLayer, arm: FakeArm) -> None:
    layer.send(JointTargets(HOME, 0))
    layer.fault("timeout", "It took too long.")
    for _ in range(3):
        with pytest.raises(SafetyStop, match="It took too long") as stopped:
            layer.send(JointTargets(HOME, 0))
        assert stopped.value.code == "timeout"
    arm.lies = {"problems": ("the elbow is hot",)}
    with pytest.raises(SafetyStop, match="the elbow is hot"):
        layer.reset()
    assert layer.state is State.fault
    arm.lies = {}
    layer.reset()
    with pytest.raises(WrongState, match="enable"):
        layer.send(JointTargets(HOME, 0))
    assert arm.count("write") == 1
    layer.enable()
    layer.send(JointTargets(HOME, 0))
    assert arm.count("write") == 2


def test_the_profile_says_how_to_stop(tmp_path: Path, arm: FakeArm) -> None:
    robot = Robot.load(copy(tmp_path, ("stop_mode: hold", "stop_mode: release")))
    layer = SafetyLayer(arm, robot)
    for end in ("stop", "fault", "disconnect"):
        if layer.state is State.fault:
            layer.reset()
        for call in ("connect", "enable", "send"):
            with contextlib.suppress(WrongState):
                CALLS[call](layer)
        assert layer.state is State.running
        CALLS[end](layer)
    assert arm.modes == ["release"] * 3


# --- Stopping from somewhere else -----------------------------------------------------------------


@pytest.mark.parametrize("call", ["read", "write"])
@pytest.mark.parametrize("end", ["stop", "fault"])
def test_a_stop_in_the_middle_of_a_send(
    layer: SafetyLayer, arm: FakeArm, call: str, end: str
) -> None:
    layer.send(JointTargets(HOME, 0))
    other = threading.Thread(target=CALLS[end], args=[layer])

    def someone_presses_stop() -> None:
        other.start()
        time.sleep(0.05)
        assert other.is_alive()  # it waits for this call to the arm

    arm.meanwhile = {call: someone_presses_stop}
    with pytest.raises(SafetyStop) as stopped:
        layer.send(JointTargets(HOME, 0))
    other.join()
    assert stopped.value.code == ("stopped_by_user" if end == "stop" else "timeout")
    assert [name for name, _, _ in arm.log][-2:] == [call, "stop"]
    assert arm.count("write") == (1 if call == "read" else 2)
    if end == "stop":
        layer.send(JointTargets(HOME, 0))  # whoever sends again means it
    else:
        with pytest.raises(SafetyStop, match="It took too long"):
            layer.send(JointTargets(HOME, 0))


@pytest.mark.parametrize("call", ["read", "write", "enable", "stop"])
@pytest.mark.parametrize("end", ["stop", "fault"])
def test_a_stop_from_a_signal_handler(arm: FakeArm, sketch: Robot, call: str, end: str) -> None:
    """It runs in the middle of any other call, on the same thread, and must not wait for that."""
    layer = SafetyLayer(arm, sketch)
    layer.connect()
    if call != "enable":
        layer.enable()
        layer.send(JointTargets(HOME, 0))
    arm.meanwhile = {call: lambda: CALLS[end](layer)}
    with contextlib.suppress(SafetyStop):
        CALLS[{"read": "send", "write": "send"}.get(call, call)](layer)
    assert layer.state is (State.holding if end == "stop" else State.fault)
    assert arm.log[-1][0] == "stop"


def test_nothing_else_can_interrupt_a_send(layer: SafetyLayer, arm: FakeArm) -> None:
    class Sneaky:
        def __float__(self) -> float:
            layer.send(JointTargets(HOME, 0))
            return 0

    with pytest.raises(SafetyStop, match="isn't 5 joint angles"):
        layer.send(JointTargets(HOME, cast(float, Sneaky())))
    layer.reset()
    layer.enable()
    arm.meanwhile = {"write": lambda: layer.send(JointTargets(HOME, 0))}
    with pytest.raises(SafetyStop, match="can interrupt another call"):
        layer.send(JointTargets(HOME, 0))
    assert arm.count("write") == 1
    assert arm.modes == ["hold", "hold"]


def test_ctrl_c_in_the_middle_of_a_send(layer: SafetyLayer, arm: FakeArm) -> None:
    def press() -> None:
        raise KeyboardInterrupt

    arm.meanwhile = {"write": press}
    with pytest.raises(KeyboardInterrupt):
        layer.send(JointTargets(HOME, 0))
    assert arm.modes == ["hold"]
    with pytest.raises(SafetyStop, match=r"Someone pressed Ctrl\+C") as stopped:
        layer.send(JointTargets(HOME, 0))
    assert stopped.value.code == "stopped_by_user"


def test_disconnecting_makes_up_for_a_stop_that_was_interrupted(
    layer: SafetyLayer, arm: FakeArm
) -> None:
    def press() -> None:
        arm.meanwhile = {}
        raise KeyboardInterrupt

    layer.send(JointTargets(HOME, 0))
    arm.meanwhile = {"stop": press}
    with pytest.raises(KeyboardInterrupt):
        layer.fault("hardware_fault", "It smells burnt.")
    assert arm.modes == ["hold"]  # it was asked, but nobody knows whether it heard
    layer.disconnect()
    assert arm.modes == ["hold", "hold"]


def test_a_stop_gets_through_after_ctrl_c_at_any_moment(layer: SafetyLayer, arm: FakeArm) -> None:
    def press_at(moment: int) -> bool:
        """Press it when a send gets to one of its lines. False if it has no such line."""
        lines = count()

        def trace(frame: FrameType, event: str, arg: object) -> Any:
            if Path(frame.f_code.co_filename).parent.name != "safety":
                return None
            if event == "line" and next(lines) == moment:
                raise KeyboardInterrupt
            return trace

        before = sys.gettrace()
        sys.settrace(trace)
        try:
            layer.send(JointTargets(HOME, 0))
        except KeyboardInterrupt:
            return True
        finally:
            sys.settrace(before)
        return False

    moment = 0
    while press_at(moment):
        layer.stop()
        assert arm.modes, moment
        if layer.state is State.fault:
            layer.reset()
            layer.enable()
        arm.modes.clear()
        layer.send(JointTargets(HOME, 0))
        moment += 1
    assert moment > 100


@pytest.mark.parametrize("end", ["stop", "fault"])
def test_a_stop_gets_through_to_a_loop_that_never_rests(
    layer: SafetyLayer, arm: FakeArm, end: str
) -> None:
    waited = []
    for _ in range(20):
        if layer.state is State.fault:
            layer.reset()
            layer.enable()
        going = threading.Event()

        def loop(going: threading.Event = going) -> None:
            with contextlib.suppress(SafetyStop):
                while True:
                    layer.send(JointTargets(HOME, 0))
                    going.set()

        sender = threading.Thread(target=loop)
        sender.start()
        going.wait()
        before = time.perf_counter()
        CALLS[end](layer)
        waited.append(time.perf_counter() - before)
        written = arm.count("write")
        sender.join()
        assert arm.count("write") == written
    assert np.median(waited) < 0.05


# --- What it says ---------------------------------------------------------------------------------


def test_it_does_not_repeat_itself(layer: SafetyLayer, arm: FakeArm, said: list[str]) -> None:
    for times in (1, 2):
        rush(layer, arm, np.radians([0, 100, 0, 90, 0]), ticks=400)
        assert said.count("The arm holds back, because the hand would touch the table.") == times
        assert len(said) <= 6 * times - 3
        layer.stop()
        rush(layer, arm, HOME)
        layer.stop()


def test_a_listener_that_gets_in_the_way(sketch: Robot, arm: FakeArm) -> None:
    layer: SafetyLayer
    heard = []

    def listen(sentence: str) -> None:
        heard.append(layer.read())  # it may use the layer
        raise RuntimeError("the screen is gone")

    layer = SafetyLayer(arm, sketch, on_event=listen)
    layer.connect()
    layer.enable()
    layer.send(JointTargets(HOME, 0))
    layer.stop()
    assert layer.state is State.holding
    assert len(heard) == 1


# --- With a simulated arm, and how long it takes --------------------------------------------------


def test_it_moves_a_simulated_arm(sketch: Robot) -> None:
    simulation, said = Simulation(sketch), list[str]()
    layer = SafetyLayer(simulation, sketch, on_event=said.append)
    layer.connect()
    try:
        layer.enable()
        start, goal = layer.read().joints, np.radians([40, 20, -10, 60, 90])
        for wanted in smoothly(partial(line, start, goal)):
            assert layer.send(JointTargets(wanted, 1)).joints == pytest.approx(wanted, abs=1e-12)
        for _ in range(25):
            layer.send(JointTargets(goal, 1))
        state = layer.read()
        assert np.degrees(state.joints) == pytest.approx(np.degrees(goal), abs=1)
        assert state.gripper == pytest.approx(1, abs=0.02)
        assert not said
    finally:
        layer.disconnect()
    assert layer.state is State.disconnected


def test_it_is_fast_enough(layer: SafetyLayer, arm: FakeArm) -> None:
    took = []
    for i in range(300):
        wanted = HOME + np.radians(30) * math.sin(i / 25) * np.array([1, 0.5, -1, 1, 2])
        before = time.perf_counter()
        layer.send(JointTargets(wanted, 0))
        took.append(time.perf_counter() - before)
    assert np.median(took) < TICK / 4  # it takes a fraction of that, but not on every computer
