"""Between the hand and the joints, for a policy that only knows the hand.

What it hears and says are the numbers in `skill.HAND`, and they mean the same on every arm. This
turns them into joint angles, and the safety layer checks those as always. It suits work from above:
the policy never says how far the hand leans, because an arm with five joints can't choose that.
"""

import math
from collections.abc import Sequence

import numpy as np

from ropaca import frames
from ropaca.kinematics import Kinematics
from ropaca.protocol import Pose
from ropaca.robot import Robot
from ropaca.runtime.planner import GAP, TURN
from ropaca.types import Array

# A cube looks the same after a quarter turn. So each arm may choose the easiest of the four.
SAME = 4
# If only one finger moves, the cube has to be this far from the other one, as in `Planner.grasp`.
BESIDE = 0.025 / 2 + GAP
# How far the last joint may turn from home, in radians, before the hand takes another quarter turn,
# and how far it stays away from its own ends, if one of them is nearer than that.
TWIST, SPARE = math.radians(60), math.radians(10)
# How much of the way home the arm takes with every action, if that doesn't move the hand.
HOMEWARD = 0.3
# The more it may lean, the less the direction counts beside the turn. It never beats the place.
LEAN = math.radians(90)
# Metres. A place further than this outside of the workspace is as good as this far.
OUTSIDE = 0.1


class Hand:
    def __init__(self, robot: Robot) -> None:
        pivots = robot.profile.gripper.type == "pivot"
        self._kinematics = Kinematics(robot, aside=BESIDE if pivots else 0)
        self._home = robot.home
        to_the_end = float(abs(robot.limits[-1] - robot.home[-1]).min())
        self._twist = min(TWIST, to_the_end - SPARE)
        low, high = np.array(robot.profile.limits.workspace)
        self._low, self._high = low - OUTSIDE, high + OUTSIDE

    def numbers(self, joints: Array, gripper: float) -> tuple[float, ...]:
        """Where the hand is."""
        pose = self._kinematics.tool(joints)
        turn = SAME * _turn(pose)
        return (*pose.position, math.cos(turn), math.sin(turn), float(gripper))

    def joints(self, numbers: Sequence[float], near: Array) -> Array:
        """How the arm gets its hand there, or as close as it can, from a posture `near` that.

        The place comes first, then the turn. The hand points as straight down as it can.
        """
        *place, c, s, _ = map(float, numbers)
        x, y, z = np.clip(place, self._low, self._high).tolist()
        now, quarter, home = _turn(self._kinematics.tool(near)), math.tau / SAME, self._home
        turn = now + math.remainder(math.atan2(s, c) / SAME - now, quarter)
        # An arm with spare joints would slowly fold up otherwise.
        near = near + HOMEWARD * (home - near)

        def turned(by: float) -> Array:
            pose = Pose(position=(x, y, z), rotation=frames.pointing_down(turn + by))
            return self._kinematics.near(pose, near, tilt=LEAN, turn=TURN)

        def twisted(joints: Array) -> float:
            return float(abs(joints[-1] - home[-1]))

        posture = turned(0)
        if twisted(posture) > self._twist:  # before the wrist gets to its limit
            posture = min(posture, turned(quarter), turned(-quarter), key=twisted)
        return posture

    def missing(self, numbers: Sequence[float], joints: Array) -> float:
        """How far the hand is from the place in these numbers, in metres."""
        return math.dist(self._kinematics.tool(joints).position, numbers[:3])


def _turn(pose: Pose) -> float:
    """How a hand would be turned if it were tipped over the shortest way until it points down."""
    assert pose.rotation is not None  # noqa: S101 - where the tool is always has one
    _, across, ahead = frames.matrix(pose.rotation).T
    down = np.array([0, 0, -1])
    axis = np.cross(ahead, down)
    upright = across + np.cross(axis, across) + axis * (axis @ across) / (1 + ahead @ down)
    return math.atan2(upright[1], upright[0])
