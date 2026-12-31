"""Between a policy's numbers and an arm's joints.

A policy knows neither names nor units. The skill's manifest has both, and only this file uses them.
Most policies think in the joints of one kind of arm. `ByHand` is for those that only know the hand.
"""

import itertools
import math
from collections import deque
from collections.abc import Iterator, Sequence

import numpy as np

from ropaca.robot import Robot
from ropaca.runtime.controller import Controller
from ropaca.runtime.hand import Hand
from ropaca.safety.layer import FOLLOWS, HANGS
from ropaca.schemas import LearnedSkill, Skill
from ropaca.schemas.skill import HAND
from ropaca.types import TICK, Array, JointTargets, RobotState

# What the gripper is called in a manifest, whatever the arm calls it.
GRIPPER = "gripper"

# Rounding alone doesn't make a movement too fast.
ROUNDING = 1e-6

# Metres. If the hand can't get this close to a place, the arm can't reach it. A policy is hardly
# ever more exact than this.
REACHED = 0.01

# Metres a second. The arms in the examples may move their hand this fast. One that may not gets
# more time for the same way, or it would never get to where the policy believes it to be.
USUAL = 0.5

# An arm hangs a little below where it is told to go, and a policy that goes on from there gets
# further away with every look. So after each look, what is missing is added, up to as much as the
# safety layer allows an arm to hang. A moving arm is also a little behind, and that isn't hanging.
# So only what is outside of its way in the last ticks counts.
BEHIND = round(FOLLOWS / TICK)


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
        self.too_far = 0  # and how many were for a place where the hand can't get at all
        self.aim: JointTargets | None = None  # where `steer` wants the arm now
        self._aims: deque[Array] = deque(maxlen=BEHIND + 1)  # and where it did just before

    @classmethod
    def of(cls, skill: LearnedSkill, robot: Robot, speed: float) -> "Adapter":
        """The skill has to suit this arm. `speed` also stretches the time."""
        policy = skill.model
        if skill.action.space == "ee":
            follows = skill.action.follows
            return ByHand(robot, skill.action.rate_hz * speed, speed, follows=follows)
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
        _check(actions, len(self._told))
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
            if self.aim:
                self._aims.append(self.aim.joints)
            return self.aim or sent

        controller.steer(step, lambda: waits and bool(way))
        return end


class ByHand(Adapter):
    """For a policy that knows no joints and only says where the hand should go."""

    def __init__(
        self, robot: Robot, rate_hz: float, speed: float, *, follows: bool = False
    ) -> None:
        super().__init__(robot, rate_hz * _pace(robot), speed, degrees=False)
        self._hand = Hand(robot, follows=follows)
        self._hangs: Array = np.zeros(len(robot.joints))
        self._last: Array | None = None  # the posture for the last action, reached or not

    def state(self, state: RobotState | JointTargets) -> tuple[float, ...]:
        return self._hand.numbers(state.joints, state.gripper)

    def way(
        self, actions: Sequence[Sequence[float]], start: JointTargets
    ) -> Iterator[JointTargets]:
        _check(actions, len(HAND))
        near, postures = start.joints if self._last is None else self._last, []
        for action in actions:
            near = self._last = self._hand.joints(action, near)
            self.too_far += self._hand.missing(action, near) > REACHED
            postures.append([*(near + self._hangs), 100 * action[-1]])
        yield from super().way(postures, start)

    def steer(
        self,
        controller: Controller,
        actions: Sequence[Sequence[float]],
        *,
        most: int | None = None,
        waits: bool = True,
    ) -> JointTargets:
        if self.aim and not controller.state.estimated:
            # A copy, because on a real arm the control thread goes on adding to it.
            way = np.array(list(self._aims) or [self.aim.joints]) - self._hangs
            is_at = controller.state.joints
            missing = is_at.clip(way.min(axis=0), way.max(axis=0)) - is_at
            self._hangs = np.clip(self._hangs + missing, -HANGS, HANGS)
        return super().steer(controller, actions, most=most, waits=waits)


def pace(skill: Skill, robot: Robot) -> float:
    """How much of the usual pace of this skill the arm can keep up with. All its time limits grow
    along with that."""
    by_hand = isinstance(skill, LearnedSkill) and skill.action.space == "ee"
    return _pace(robot) if by_hand else 1.0


def _pace(robot: Robot) -> float:
    return min(1.0, robot.profile.limits.max_tool_speed_mps / USUAL)


def _check(actions: Sequence[Sequence[float]], count: int) -> None:
    for action in actions:
        if len(action) != count:
            raise NotForThisArm(f"The model gave {len(action)} numbers, and this takes {count}.")
        if not all(map(math.isfinite, action)):
            raise NotForThisArm("The model answered with something that isn't a number.")
