"""Between a policy's numbers and an arm's joints.

A policy knows neither names nor units. The skill's manifest has both, and only this file uses them.
"""

import math
from collections.abc import Iterator, Sequence

import numpy as np

from ropaca.robot import Robot
from ropaca.schemas import LearnedSkill
from ropaca.types import TICK, Array, JointTargets, RobotState

# What the gripper is called in a manifest, whatever the arm calls it.
GRIPPER = "gripper"

# Rounding alone doesn't make a movement too fast.
ROUNDING = 1e-6


def names(robot: Robot) -> list[str]:
    """What the numbers of a policy for this arm can be."""
    return [*(joint.name for joint in robot.profile.joints), GRIPPER]


class Adapter:
    def __init__(self, skill: LearnedSkill, robot: Robot, speed: float) -> None:
        """The skill has to suit this arm. `speed` caps every movement, and stretches the time."""
        ours, theirs = names(robot), skill.model.outputs.action
        self._seen = [ours.index(name) for name in skill.model.inputs.state]
        self._told = [theirs.index(name) for name in ours]
        joint = math.degrees(1) if skill.model.joint_units == "degrees" else 1.0
        self._units: Array = np.array([joint] * len(robot.joints) + [100.0])
        self._ticks = 1 / (skill.action.rate_hz * speed * TICK)  # for each action
        self._fastest: Array = robot.max_speed * speed * TICK
        self.too_fast = 0  # how many actions were further away than the arm gets in time

    def state(self, state: RobotState) -> tuple[float, ...]:
        """What the policy gets to know about the arm."""
        ours = np.append(state.joints, state.gripper) * self._units
        return tuple(ours[self._seen].tolist())

    def way(
        self, actions: Sequence[Sequence[float]], start: JointTargets
    ) -> Iterator[JointTargets]:
        """A target for every tick, in straight lines from one action to the next.

        No joint is asked to turn faster than it may. The safety layer would take that for a mistake
        in ropaca. Raises ValueError if the actions can't be meant for this arm.
        """
        count = len(self._told)
        for action in actions:
            if len(action) != count:
                raise ValueError(f"The model gave {len(action)} numbers, and this takes {count}.")
            if not all(map(math.isfinite, action)):
                raise ValueError("The model answered with something that isn't a number.")
        joints, gripper, passed = start.joints, start.gripper, 0
        for number, action in enumerate(actions, 1):
            wanted = np.array(action, dtype=float)[self._told] / self._units
            ticks = max(1, round(number * self._ticks) - passed)
            passed += ticks
            step = (wanted[:-1] - joints) / ticks
            times = float(np.max(abs(step) / self._fastest))
            if times > 1 + ROUNDING:
                self.too_fast += 1
                step /= times
            fingers = (min(max(float(wanted[-1]), 0.0), 1.0) - gripper) / ticks
            for _ in range(ticks):
                joints, gripper = joints + step, min(max(gripper + fingers, 0.0), 1.0)
                yield JointTargets(joints, gripper)
