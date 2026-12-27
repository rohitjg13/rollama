"""Between a policy's numbers and an arm's joints.

A policy knows neither names nor units. The skill's manifest has both, and only this file uses them.
"""

import itertools
import math
from collections import deque
from collections.abc import Iterator, Sequence

import numpy as np

from ropaca.robot import Robot
from ropaca.runtime.controller import Controller
from ropaca.schemas import LearnedSkill
from ropaca.types import TICK, Array, JointTargets, RobotState

# What the gripper is called in a manifest, whatever the arm calls it.
GRIPPER = "gripper"

# Rounding alone doesn't make a movement too fast.
ROUNDING = 1e-6


class NotForThisArm(ValueError):
    """These numbers can't be meant for this arm."""


def names(robot: Robot) -> list[str]:
    """What the numbers of a policy for this arm can be."""
    return [*(joint.name for joint in robot.profile.joints), GRIPPER]


class Adapter:
    def __init__(
        self,
        robot: Robot,
        rate_hz: float,
        speed: float,
        *,
        state: Sequence[str] = (),
        action: Sequence[str] = (),
        degrees: bool = True,
    ) -> None:
        """For `rate_hz` actions a second. `speed` caps every movement.

        `state` and `action` are the policy's own order of the names, if it has one.
        """
        ours = names(robot)
        self._seen = [ours.index(name) for name in state or ours]
        self._told = [(action or ours).index(name) for name in ours]
        joint = math.degrees(1) if degrees else 1.0
        self._units: Array = np.array([joint] * len(robot.joints) + [100.0])
        self._ticks = 1 / (rate_hz * TICK)  # for each action
        self._due = 0.0  # ticks that rounding has kept back so far, or given too early
        self._fastest: Array = robot.max_speed * speed * TICK
        self.too_fast = 0  # how many actions were further away than the arm gets in time
        self.aim: JointTargets | None = None  # where `steer` wants the arm now

    @classmethod
    def of(cls, skill: LearnedSkill, robot: Robot, speed: float) -> "Adapter":
        """The skill has to suit this arm. `speed` also stretches the time."""
        policy = skill.model
        return cls(
            robot,
            skill.action.rate_hz * speed,
            speed,
            state=policy.inputs.state,
            action=policy.outputs.action,
            degrees=policy.joint_units == "degrees",
        )

    def state(self, state: RobotState | JointTargets) -> tuple[float, ...]:
        """What the policy gets to know about the arm."""
        ours = np.append(state.joints, state.gripper) * self._units
        return tuple(ours[self._seen].tolist())

    def way(
        self, actions: Sequence[Sequence[float]], start: JointTargets
    ) -> Iterator[JointTargets]:
        """A target for every tick, in straight lines from one action to the next.

        No joint is asked to turn faster than it may. The safety layer would take that for a mistake
        in ropaca. Raises NotForThisArm if the actions can't be.
        """
        count = len(self._told)
        for action in actions:
            if len(action) != count:
                raise NotForThisArm(
                    f"The model gave {len(action)} numbers, and this takes {count}."
                )
            if not all(map(math.isfinite, action)):
                raise NotForThisArm("The model answered with something that isn't a number.")
        joints, gripper = start.joints, start.gripper
        for action in actions:
            wanted = np.array(action, dtype=float)[self._told] / self._units
            self._due += self._ticks
            ticks = max(1, round(self._due))
            self._due -= ticks
            step = (wanted[:-1] - joints) / ticks
            times = float(np.max(abs(step) / self._fastest))
            if times > 1 + ROUNDING:
                self.too_fast += 1
                step /= times
            fingers = (min(max(float(wanted[-1]), 0.0), 1.0) - gripper) / ticks
            for _ in range(ticks):
                joints, gripper = joints + step, min(max(gripper + fingers, 0.0), 1.0)
                yield JointTargets(joints, gripper)

    def steer(
        self,
        controller: Controller,
        actions: Sequence[Sequence[float]],
        *,
        most: int | None = None,
        waits: bool = True,
    ) -> JointTargets:
        """Move from where the last actions ended along these, for `most` ticks. Then the arm holds.

        Returns where they end. Unless it `waits`, that is before the arm gets there. Raises
        NotForThisArm as `way` does.
        """
        # Not from where the arm is, because it may still be on its way there.
        start = self.aim = self.aim or controller.sent
        way = deque(itertools.islice(self.way(actions, start), most)) or deque([start])
        end = way[-1]

        def step(sent: JointTargets) -> JointTargets:
            # The control thread goes on calling this while the policy thinks. Then the arm holds.
            if way:
                self.aim = way.popleft()
            return self.aim or sent

        controller.steer(step, lambda: waits and bool(way))
        return end
