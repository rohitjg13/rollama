"""One run of a skill. It answers what the skill asks for, and judges how the run went."""

import math
from collections.abc import Callable, Mapping, Sequence
from typing import Any

import numpy as np
from numpy.typing import NDArray

from rollama import frames, objects, perception, protocol
from rollama.kinematics import plan
from rollama.objects import Thing
from rollama.protocol import Pose, Refused, Result, Target
from rollama.runtime.controller import Controller
from rollama.runtime.planner import Planner
from rollama.runtime.story import tell
from rollama.schemas import Skill
from rollama.schemas.skill import FailureCode
from rollama.sim import Simulation
from rollama.types import TICK, Array, Camera, View

# A picture older than this says nothing about where things are now.
STALE = 0.5

# A thing has been lifted if it is this much higher than it was, some time after the arm stopped.
LIFTED = 0.03
STEADY = 0.5

# Fingers that stay this much further open than they were told to have something between them.
HELD = 0.003

# Two postures count as the same if no joint differs by more than this.
SAME_PLACE = math.radians(1)


class Session:
    def __init__(
        self,
        planner: Planner,
        controller: Controller,
        cameras: Mapping[str, Camera],
        skill: Skill,
        *,
        speed: float,
        share: Callable[[NDArray[np.uint8]], tuple[int, ...]],
        say: Callable[[str], None],
        simulation: Simulation | None = None,
        true_positions: bool = False,
    ) -> None:
        """`speed` caps every movement, and `share` gives an image to the skill. `say` gets a
        sentence whenever something has happened.

        `true_positions` lets a simulated run see without its camera, to tell mistakes in seeing
        from mistakes in moving. Such a run says nothing about how well the skill works.
        """
        self._planner = planner
        self._controller = controller
        self._cameras = cameras
        self._skill = skill
        self._speed = speed
        self._share = share
        self._say = say
        self._simulation = simulation
        self._true_positions = true_positions
        self._robot = planner.robot
        # What the skill has looked for, so that lifting the wrong thing never counts as success.
        self._wanted: Thing | None = None
        self._way_down: tuple[Pose, list[Array]] | None = None
        self._has_held = False
        self._verdict: Result | None = None

    def handle(self, request: protocol.Request[Any]) -> Any:
        """The answer to a request. Raises Refused if it can't be done."""
        if not isinstance(request, protocol.CheckSuccess | protocol.Log):
            self._verdict = None  # things may change now
        before = self._planner.kinematics.tool(self._controller.state.joints).position
        try:
            self._controller.wait(TICK)  # so that a skill that asks for ever runs out of time
            answer = self._answer(request)
        except Refused as refused:
            self._say(str(refused))
            raise
        if happened := tell(request, answer, before):
            self._say(happened)
        return answer

    def _answer(self, request: protocol.Request[Any]) -> Any:
        match request:
            case protocol.Find():
                return self._find(request.description)
            case protocol.TakeImage():
                return self._share(self._look(request.camera).image)
            case protocol.PlanGrasp():
                return self._planner.grasp(request.target, protocol.HOVER, self._joints)
            case protocol.CanReach():
                return self._can_reach(request.pose, request.above)
            case protocol.Move():
                return self._move(request)
            case protocol.GoHome():
                return self._go([[self._joints, self._robot.home]], request.speed)
            case protocol.WhereIsTool():
                return self._planner.kinematics.tool(self._controller.state.joints)
            case protocol.SetGripper():
                return self._grip(request.opening)
            case protocol.IsHolding():
                return self._is_holding()
            case protocol.Wait():
                return self._controller.wait(request.seconds)
            case protocol.CheckSuccess():
                return self.verdict()
            case protocol.Log():
                return None  # it is told like everything else
        raise Refused("hardware_fault", f"A skill can't ask for `{type(request).__name__}` now.")

    @property
    def _joints(self) -> Array:
        """Where the arm was last told to be. Movements start here, so that they never jump."""
        return self._controller.sent.joints

    # --- Seeing ---

    def _look(self, role: str) -> View:
        if role not in self._cameras:
            has = ", ".join(self._cameras) or "none"
            raise Refused("hardware_fault", f"There is no `{role}` camera. This arm has: {has}.")
        view = self._cameras[role].take()
        age = self._controller.state.time - view.time
        if age > STALE:
            raise Refused(
                "hardware_fault", f"The {role} camera's last picture is {age:.1f} seconds old."
            )
        return view

    def _find(self, description: str) -> tuple[Target, ...]:
        try:
            thing = self._wanted = objects.parse(description)
        except objects.UnknownThing as error:
            raise Refused("object_not_found", str(error)) from None
        if self._true_positions and self._simulation:
            return _find_without_looking(self._simulation, thing)
        # The camera that the skill needs, or else whichever there is.
        needs = [camera.role for camera in self._skill.requires.cameras]
        role = next(iter([*needs, *self._cameras]), "front")
        return tuple(perception.find(self._look(role), thing))

    # --- Moving ---

    def _can_reach(self, pose: Pose, above: float) -> bool:
        gripper = self._controller.sent.gripper
        try:
            if above:
                self._planner.way_down(pose, above, self._joints, gripper)
            else:
                self._planner.reach(pose, self._joints, gripper)
        except Refused:
            return False
        return True

    def _move(self, move: protocol.Move) -> None:
        gripper, start = self._controller.sent.gripper, self._joints
        if move.above:
            way = self._planner.way_down(move.pose, move.above, start, gripper)
            self._go([[start, way[0]], [start, self._robot.home, way[0]]], move.speed)
            # Remember it: this way down was checked before the arm went above it.
            self._way_down = (move.pose, way)
        elif move.straight:
            self._go([self._straight_to(move.pose)], move.speed)
        else:
            there = self._planner.reach(move.pose, start, gripper)
            self._go([[start, there], [start, self._robot.home, there]], move.speed)

    def _straight_to(self, pose: Pose) -> list[Array]:
        start = self._joints
        if self._way_down and self._way_down[0] == pose:
            way = self._way_down[1]
            if np.abs(way[0] - start).max() < SAME_PLACE:
                return [start, *way[1:]]
        return self._planner.line(start, pose, self._controller.sent.gripper)

    def _go(self, ways: Sequence[Sequence[Array]], speed: float) -> None:
        """Take the first of these ways on which the arm hits nothing."""
        why: str | None = None
        for way in ways:
            motion = plan(self._planner.kinematics, way, speed * self._speed)
            if motion.duration > self._controller.left:
                raise Refused(
                    "timeout",
                    f"That movement would take {motion.duration:.0f} seconds, and the run may only "
                    f"last {self._controller.left:.0f} more.",
                )
            times = np.arange(0, motion.duration + TICK, TICK)
            gripper = self._controller.sent.gripper
            found = (self._planner.obstacle(motion.at(time), gripper) for time in times)
            blocked = next((what for what in found if what), None)
            if blocked is None:
                return self._controller.follow(motion)
            why = why or blocked
        raise Refused("collision_risk", f"The arm can't go there safely, because {why}.")

    def go_home(self, speed: float) -> None:
        self._go([[self._joints, self._robot.home]], speed)

    # --- Holding ---

    def _grip(self, opening: float) -> None:
        now = self._controller.sent
        if why := self._planner.free_to_move(now.joints, now.gripper, opening):
            verb = "open" if opening > now.gripper else "close"
            raise Refused("collision_risk", f"The gripper can't {verb} here, because {why}.")
        self._controller.grip(opening, self._robot.profile.gripper.seconds_to_close)
        self._has_held = self._has_held or bool(self._is_holding())

    def _is_holding(self) -> bool | None:
        state = self._controller.state
        if state.estimated:
            return None
        gap = (
            state.gripper - self._controller.sent.gripper
        ) * self._robot.profile.gripper.max_opening
        return bool(gap > HELD)

    # --- Judging ---

    def verdict(self) -> Result:
        """Did it work? `success` is None if only a person can tell."""
        if self._verdict is None:
            self._verdict = self._judge()
        return self._verdict

    def _judge(self) -> Result:
        if self._skill.success.check == "completed":
            return Result(success=True)
        self._controller.wait(STEADY)
        if self._simulation:
            return self._judge_by_truth(self._simulation)
        holding = self._is_holding()
        if holding is None:
            return Result(
                success=None, message="This arm can't feel whether it is holding anything."
            )
        if holding:
            return Result(success=True, message="It is holding something.")
        return self._empty_handed("The gripper is empty.")

    def _judge_by_truth(self, simulation: Simulation) -> Result:
        now = simulation.truth()
        for known in simulation.objects:
            thing = Thing(known.colour, known.shape)
            height = now[known.name].position[2] - known.position[2]
            if height > LIFTED and self._wanted in (None, thing):
                return Result(success=True, message=f"The {thing} is {height * 100:.0f} cm up.")
        return self._empty_handed(f"The {self._wanted or 'object'} is still on the table.")

    def _empty_handed(self, message: str) -> Result:
        code: FailureCode = "dropped" if self._has_held else "grasp_missed"
        return Result(success=False, code=code, message=message)


def _find_without_looking(simulation: Simulation, thing: Thing) -> tuple[Target, ...]:
    truth = simulation.truth()
    found = []
    for known in simulation.objects:
        if (known.colour, known.shape) == thing:
            pose = truth[known.name]
            assert pose.rotation is not None  # noqa: S101 - truth always has one
            length = frames.matrix(pose.rotation)[:, 0]
            found.append(
                Target(
                    colour=known.colour,
                    shape=known.shape,
                    position=pose.position,
                    size=known.size,
                    turn=math.atan2(length[1], length[0]),
                )
            )
    return tuple(sorted(found, key=lambda target: math.hypot(*target.position[:2])))
