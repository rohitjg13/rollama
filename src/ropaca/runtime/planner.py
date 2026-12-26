"""Works out how the arm can get somewhere and hold something. It never moves the arm."""

import functools
import math
from collections.abc import Callable

import numpy as np

from ropaca import frames
from ropaca.kinematics import Kinematics, OutOfReach
from ropaca.protocol import Grasp, Pose, Refused, Target
from ropaca.robot import Robot
from ropaca.types import Array

# How far the hand may lean, and how far it may be turned, where the skill doesn't say.
TILT = math.radians(15)
TURN = math.radians(10)

# Above a thing the hand may lean as much as it has to. Asking for a straight hand there as well
# would make many places look out of reach that aren't.
RELAXED = math.radians(45)
ANY_TURN = math.pi

# The hand works this much higher than it has to, because no real arm is exact. Fingers go at most
# this far down over a thing.
SPARE = 0.003
GRIP_DEPTH = 0.025

# Radians for each metre: how far a joint may turn while the hand comes straight up. An arm with
# five or six joints needs up to 7. One with more can also swing its elbow, which takes long.
GENTLE = 10

# Millimetres. From here the hand goes down until it touches something, to see how low it can get.
DESCENT = 50

# How many openings to look at while the gripper closes. A finger that swings is lowest halfway.
CLOSING = 30

# Between a thing and a finger that can't move out of its way. Wide enough for a small mistake in
# where the thing is, and narrow enough that the other finger doesn't have to push it far.
GAP = 0.012

# Seen from the arm, a ball can be held from any side.
BALL_TURNS = tuple(math.radians(turn) for turn in (0, 90, 180, 270, 45, 135, 225, 315))

type Obstacle = Callable[[Array, float], str | None]


class Planner:
    def __init__(
        self, robot: Robot, kinematics: Kinematics, obstacle: Obstacle, tilt: float = TILT
    ):
        """`tilt` is how far the hand may lean when it holds something."""
        self.robot = robot
        self.kinematics = kinematics
        self.obstacle = obstacle
        self.tilt = tilt

    @functools.cached_property
    def lowest(self) -> float:
        """How low the tool can point straight down without the hand ever touching the table.

        That depends on the hand alone. Close to the arm its own base can also be in the way, so
        this is the best of many distances.
        """

        def pose(distance: float, height: float) -> Pose:
            return Pose(position=(distance, 0, height), rotation=frames.pointing_down(0))

        lowest = DESCENT
        for distance in np.arange(0.05, self.kinematics.furthest(), 0.05).tolist():
            try:
                posture = self.reach(pose(distance, lowest / 1000), self.robot.home, gripper=1)
                while lowest > 0:
                    lower = pose(distance, (lowest - 1) / 1000)
                    posture = self.kinematics.reach(lower, posture, tilt=self.tilt, turn=TURN)
                    if self.free_to_move(posture, 1, 0):
                        break
                    lowest -= 1
            except (Refused, OutOfReach):
                continue
        # If it can't come down anywhere, that has another reason, which a movement will tell.
        return (lowest / 1000 if lowest < DESCENT else 0) + SPARE

    def reach(self, pose: Pose, start: Array, gripper: float) -> Array:
        """Joint angles for a pose. Raises Refused if there are none that are safe."""
        return self._reach(pose, start, self._clear(gripper))

    def _reach(self, pose: Pose, start: Array, clear: Callable[[Array], bool]) -> Array:
        try:
            return self.kinematics.reach(pose, start, tilt=self.tilt, turn=TURN, clear=clear)
        except OutOfReach as error:
            raise Refused("out_of_reach", str(error)) from None

    def free_to_move(self, joints: Array, gripper: float, opening: float) -> str | None:
        """What the hand would hit while the gripper moves to another opening. None if nothing."""
        openings = np.linspace(gripper, opening, CLOSING).tolist()
        found = (self.obstacle(joints, each) for each in openings)
        return next((what for what in found if what), None)

    def line(self, start: Array, pose: Pose, gripper: float) -> list[Array]:
        """Postures along a straight line to a pose."""
        try:
            return self.kinematics.line(
                start, pose, tilt=self.tilt, turn=TURN, clear=self._clear(gripper)
            )
        except OutOfReach as error:
            raise Refused("out_of_reach", str(error)) from None

    def way_down(self, pose: Pose, above: float, start: Array, gripper: float) -> list[Array]:
        """Postures from a point above a pose straight down to it, where the gripper can close.

        The pose comes first and the way up from it second, because the angle matters where the hand
        closes and not on the way there. An arm with many joints can hold its hand in the same place
        in many ways. From some of them there is no way up, or only one that turns a joint a lot.
        """
        ways: dict[bytes, list[Array]] = {}
        blocked: list[OutOfReach] = []

        def usable(there: Array) -> bool:
            if self.free_to_move(there, gripper, 0):
                return False
            try:
                way = self.kinematics.line(
                    there,
                    pose.moved(z=above),
                    tilt=RELAXED,
                    turn=ANY_TURN,
                    clear=self._clear(gripper),
                )
            except OutOfReach as error:
                blocked.append(error)
                return False
            ways[there.tobytes()] = way
            return _turning(way) <= GENTLE * above

        try:
            up = ways[self._reach(pose, start, usable).tobytes()]
        except Refused:
            if ways:
                up = min(ways.values(), key=_turning)
            elif blocked:
                raise Refused(
                    "out_of_reach", f"The arm can't come down on it from above. {blocked[0]}"
                ) from None
            else:
                raise
        return up[::-1]

    def grasp(self, target: Target, above: float, start: Array) -> Grasp:
        """Where this arm's gripper goes to pick something up from the table, coming from above.

        If the arm can't get there, the answer is still where it would have to go.
        """
        _, width, height = target.size
        opening = self.robot.profile.gripper.max_opening
        if width > opening:
            raise Refused(
                "grasp_missed",
                f"The {target.colour} {target.shape} is {width * 1000:.0f} mm wide, and this "
                f"gripper only opens {opening * 1000:.0f} mm.",
            )
        x, y, z = target.position
        top = z + height / 2
        if self.lowest > top:
            raise Refused(
                "out_of_reach",
                f"This hand can't get lower than {self.lowest * 1000:.0f} mm above the table, and "
                f"the {target.colour} {target.shape} is only {top * 1000:.0f} mm high.",
            )
        tip = max(self.lowest, top - GRIP_DEPTH)
        # One finger of a pivoting gripper can't move, so that one goes beside the thing.
        beside = 0.0
        if self.robot.profile.gripper.type == "pivot":
            beside = width / 2 + min((opening - width) / 2, GAP)

        options = []
        for turn in _turns(target):
            position = (x - beside * math.cos(turn), y - beside * math.sin(turn), tip)
            pose = Pose(position=position, rotation=frames.pointing_down(turn))
            grasp = Grasp(pose=pose, width=width)
            try:
                way = self.way_down(pose, above, start, gripper=1)
            except Refused:
                options.append((math.inf, grasp))
            else:
                options.append((float(np.abs(way[0] - start).max()), grasp))
        return min(options, key=lambda option: option[0])[1]

    def _clear(self, gripper: float) -> Callable[[Array], bool]:
        return lambda joints: self.obstacle(joints, gripper) is None


def _turning(way: list[Array]) -> float:
    """How far the busiest joint turns on this way, in radians."""
    return float(np.abs(np.diff(way, axis=0)).sum(axis=0).max())


def _turns(target: Target) -> tuple[float, ...]:
    """The directions in which two fingers can close on it."""
    if target.shape == "ball":
        heading = math.atan2(target.position[1], target.position[0])
        return tuple(heading + turn for turn in BALL_TURNS)
    across = target.turn + math.pi / 2
    if target.shape == "block":  # only across it, never along it
        return across, across + math.pi
    return across, across + math.pi / 2, across + math.pi, across + 3 * math.pi / 2
