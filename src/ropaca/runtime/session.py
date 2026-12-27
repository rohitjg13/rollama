"""One run of a skill. It answers what the skill asks for, and judges how the run went."""

import contextlib
import math
from collections.abc import Callable, Mapping, Sequence
from typing import Any

import numpy as np
from numpy.typing import NDArray

from ropaca import checks, frames, objects, perception, protocol
from ropaca.kinematics import plan
from ropaca.objects import Thing
from ropaca.protocol import ParamValue, Pose, Refused, Result, Target
from ropaca.runtime.controller import Controller
from ropaca.runtime.planner import Planner
from ropaca.runtime.story import tell
from ropaca.schemas import Skill
from ropaca.schemas.skill import Completed, FailureCode, ObjectLifted
from ropaca.sim import Simulation
from ropaca.types import TICK, Array, Camera, View

# A picture older than this says nothing about where things are now.
STALE = 0.5

# Seconds. What somebody sees after this long counts, so nothing may still slip or fall over.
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
        params: Mapping[str, ParamValue],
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
        self._params = params
        self._speed = speed
        self._share = share
        self._say = say
        self._simulation = simulation
        self._true_positions = true_positions
        self._robot = planner.robot
        # What the skill looked for last.
        self._wanted: Thing | None = None
        self._way_down: tuple[Pose, list[Array]] | None = None
        self._has_held = False
        self._verdict: Result | None = None

    def handle(self, request: protocol.Request[Any]) -> Any:
        """The answer to a request. Raises Refused if it can't be done."""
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
        try:
            view = self._cameras[role].take()
        except OSError as error:  # a sentence for the user
            raise Refused("hardware_fault", str(error)) from None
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
        self._controller.grip(opening, self._robot.profile.gripper.seconds_to_close / self._speed)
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

    def nothing_to_do(self) -> bool:
        """Whether a simulated scene looks from the start as it should in the end. Then even a skill
        that does nothing would count as a success."""
        if self._simulation is None or isinstance(self._skill.success, Completed):
            return False
        with contextlib.suppress(objects.UnknownThing):  # the skill gets to hear that
            return bool(self._judge_by_truth(self._simulation).success)
        return False

    def verdict(self) -> Result:
        """Did it work? `success` is None if only a person can tell.

        The first answer counts. In a simulation it says more than a real arm would ever know, so
        a skill must not be able to ask, try something else and ask again.
        """
        if self._verdict is None:
            self._verdict = self._judge()
        return self._verdict

    def _judge(self) -> Result:
        check = self._skill.success
        if isinstance(check, Completed):
            return Result(success=True)
        self._controller.wait(STEADY)
        try:
            if self._simulation:
                result = self._judge_by_truth(self._simulation)
            elif isinstance(check, ObjectLifted) and (holding := self._is_holding()) is not None:
                message = "It is holding something." if holding else "The gripper is empty."
                result = Result(success=holding, message=message)
            else:
                meaning = checks.meaning(check, self._params)
                return Result(success=None, message=f"Look at it. It worked if {meaning}.")
        except objects.UnknownThing as error:
            raise Refused("object_not_found", str(error)) from None
        if isinstance(check, ObjectLifted) and not result.success:
            code: FailureCode = "dropped" if self._has_held else "grasp_missed"
            return result.model_copy(update={"code": code})
        return result

    def _judge_by_truth(self, simulation: Simulation) -> Result:
        now, touching = simulation.truth(), simulation.touching()
        things = {each.name: Thing(each.colour, each.shape) for each in simulation.objects}
        known = [
            checks.Known(
                things[each.name], each.size, each.position, now[each.name], each.name in touching
            )
            for each in simulation.objects
        ]
        touched = [things[name] for name in simulation.touched]
        return checks.judge(self._skill.success, self._params, known, touched, self._wanted)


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
