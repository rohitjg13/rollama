"""Turns what is asked for into steps that the arm can take, and after which it can always stop."""

import itertools
import math
from collections.abc import Iterator

import mujoco
import numpy as np
from mujoco.batch import Batch
from numpy.typing import NDArray

from ropaca.safety.obstacles import ROUNDING, Obstacles
from ropaca.types import TICK, Array

POSITIONS = int(mujoco.mjtStage.mjSTAGE_POS)

# Radians. Less than the smallest step that an ordinary servo can make.
NOTICEABLE = 0.001


class Steps:
    """One step for every tick.

    A step is only taken if the arm may be in every posture of the braking movement after it. That
    movement is kept. So if no further step is allowed, there is always a safe way to stop.
    """

    def __init__(self, obstacles: Obstacles, speed: float) -> None:
        self._obstacles = obstacles
        robot = self._robot = obstacles.robot
        self._low, self._high = robot.limits.T.copy()  # others can change theirs
        # These are all for one tick.
        self._fastest: Array = robot.max_speed * speed * TICK
        self._brakes: Array = robot.max_accel * TICK**2
        self._tool_fastest = robot.profile.limits.max_tool_speed_mps * speed * TICK
        # A finger that swings can dip lower on its way than at either end. At this speed, every
        # opening on the way gets checked too.
        self._gripper_fastest = speed * TICK / robot.profile.gripper.seconds_to_close

        # One call for a whole path. In a loop, other threads could take over between any two
        # postures, and a busy one gives Python back only after 5 ms.
        longest = math.ceil(np.max(self._fastest / self._brakes)) + 1
        self._batch = Batch(obstacles.model, longest, nthread=1)
        self._states = self._batch.bind("qpos")
        self._sites = self._batch.bind("site_xpos")
        self._contacts = self._batch.bind("ncon")

    def start(self, joints: Array, gripper: float) -> None:
        """The arm stands still in this posture, which has to be an allowed one."""
        self.joints: Array = np.clip(joints, self._low, self._high)
        self.gripper = gripper
        self.step = np.zeros_like(self.joints)
        self._asked = self.joints
        self._refused: tuple[Array, float] | None = None
        self._way_out: Array = np.empty((0, len(self.joints)))
        self._tool = self._look(self.joints[None], gripper)[0][0]

    @property
    def stopping(self) -> Array:
        """How the arm comes to rest from here: a posture for each tick. It stands still in the last
        one."""
        return self._way_out if len(self._way_out) else self.joints[None]

    def take(self, joints: Array, gripper: float, *instead: Array) -> str | None:
        """Take the next step towards a posture, or as much of it as is safe. If all of it isn't, a
        whole one towards the posture `instead` goes first.

        The result is in `joints` and `gripper`. Returns a sentence about what held the arm back.
        """
        self._refused = None
        self._move_gripper(gripper)
        following = self._refused is None and 0 <= gripper <= 1
        self._move_arm([np.clip(goal, self._low, self._high) for goal in (joints, *instead)])
        if following and np.max(abs(joints - self.joints)) < NOTICEABLE:
            return None
        for posture in ((joints, gripper), self._refused):
            if posture and (why := self._obstacles(*posture)):
                return f"The arm holds back, because {why}."
        return "The arm goes slower than it was asked to, to stay inside its limits."

    def _move_arm(self, goals: list[Array]) -> None:
        wishes = [self._wish(goal) for goal in goals]
        stop = self.stopping
        gentlest = stop[0] - self.joints
        # A smaller share keeps the arm from going back and forth between full speed and braking.
        for share, (goal, wish) in itertools.product(
            (1, 0.5, 0.25), zip(goals, wishes, strict=True)
        ):
            for path in self._ways_to_stop(gentlest + share * (wish - gentlest)):
                if self._allowed(path, self.gripper):
                    self._asked = goal
                    return self._go(path)
        self._asked = goals[0]
        self._go(stop)

    def _go(self, path: Array) -> None:
        joints = np.clip(path[0], self._low, self._high)  # not even a rounding error outside
        self.step, self.joints, self._way_out = joints - self.joints, joints, path[1:]
        self._tool = self._look(joints[None], self.gripper)[0][0]

    def _move_gripper(self, wanted: float) -> None:
        """The gripper only moves if the arm could still stop with it like that."""
        least = max(0, self.gripper - self._gripper_fastest)
        most = min(1, self.gripper + self._gripper_fastest)
        gripper = min(max(wanted, least), most)
        if gripper != self.gripper and self._allowed(self.stopping, gripper):
            self.gripper = gripper

    def _wish(self, joints: Array) -> Array:
        """The best step towards a posture, as far as one joint at a time can tell."""
        # As far as the request itself has moved, and then some to catch up with it. A plain
        # difference would swing past a target that stands still, again and again.
        behind = self._asked - self.joints
        wish = joints - self._asked + np.copysign(self._stoppable(abs(behind)), behind)
        step, brakes = self.step, self._brakes
        down, up = (
            self._stoppable(self.joints - self._low),
            self._stoppable(self._high - self.joints),
        )
        least = np.maximum(np.maximum(-self._fastest, step - brakes), -down)
        most = np.minimum(np.minimum(self._fastest, step + brakes), up)
        return np.clip(wish, least, most)

    def _stoppable(self, distance: Array) -> Array:
        """The longest step after which each joint can still stop within this distance."""
        brakes = self._brakes
        ticks = np.floor((np.sqrt(1 + 8 * distance / brakes) - 1) / 2)
        longest: Array = (distance + brakes * ticks * (ticks + 1) / 2) / (ticks + 1)
        return longest

    def _ways_to_stop(self, step: Array) -> Iterator[Array]:
        """The postures from this step to a standstill, in two ways."""
        ticks = max(1, math.ceil(np.max(abs(step) / self._brakes) - ROUNDING))
        after = np.arange(ticks)[:, None]
        # All joints together, so that the arm stays on its line.
        yield self.joints + np.cumsum(step * (1 - after / ticks), axis=0)
        # Each joint as hard as it can.
        sizes = np.maximum(abs(step) - after * self._brakes, 0)
        yield self.joints + np.cumsum(np.copysign(sizes, step), axis=0)

    def _allowed(self, path: Array, gripper: float) -> bool:
        tools, fine = self._look(path, gripper)
        if not fine.all():
            self._refused = self._refused or (path[fine.argmin()], gripper)
            return False
        moves = np.linalg.norm(np.diff(tools, axis=0, prepend=self._tool[None]), axis=1)
        return bool((moves <= self._tool_fastest * (1 + ROUNDING)).all())

    def _look(self, path: Array, gripper: float) -> tuple[Array, NDArray[np.bool]]:
        """Where the tool is in each posture of a path, and which of them the arm may be in."""
        count, obstacles = len(path), self._obstacles
        for i, joints in enumerate(path):
            self._states[i] = self._robot.qpos(joints, gripper)
        self._batch.forward(np.arange(count), stage=POSITIONS)
        tools: Array = self._sites[:count, obstacles.tool].copy()
        fine = _within(path, self._low, self._high) & _within(tools, obstacles.low, obstacles.high)
        # A contact means that something is close. Whether it is too close takes a longer look.
        for close in np.flatnonzero(fine & (self._contacts[:count] > 0)):
            fine[close] = obstacles(path[close], gripper) is None
        return tools, fine


def _within(rows: Array, low: Array, high: Array) -> NDArray[np.bool]:
    inside: NDArray[np.bool] = ((rows >= low - ROUNDING) & (rows <= high + ROUNDING)).all(axis=1)
    return inside
