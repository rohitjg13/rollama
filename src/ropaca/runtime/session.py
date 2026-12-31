"""One run of a skill. It answers what the skill asks for, and judges how the run went."""

import contextlib
import math
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from typing import Any

import numpy as np
from numpy.typing import NDArray

from ropaca import checks, frames, objects, perception, protocol
from ropaca.adapter import Adapter, NotForThisArm, pace
from ropaca.kinematics import Motion, plan
from ropaca.objects import Thing
from ropaca.perception import standard
from ropaca.protocol import ParamValue, Pose, Refused, Result, Target
from ropaca.runtime.controller import Controller, Pace, as_asked
from ropaca.runtime.exact import Exact
from ropaca.runtime.planner import Held, Planner
from ropaca.runtime.story import tell
from ropaca.runtime.worker import WorkerFailed
from ropaca.schemas import LearnedSkill, Skill
from ropaca.schemas.skill import Area, Completed, FailureCode, ObjectLifted
from ropaca.sim import Simulation
from ropaca.types import TICK, Array, Camera, RobotState, View

# A picture older than this says nothing about where things are now.
STALE = 0.5

# Seconds. What somebody sees after this long counts, so nothing may still slip or fall over.
STEADY = 0.5

# Fingers that stay this much further open than they were told to have something between them.
HELD = 0.003

# Two postures count as the same if no joint differs by more than this.
SAME_PLACE = math.radians(1)
# Metres. Two places are above each other if they are at most this far apart sideways.
STRAIGHT = 0.002

# A thing is in the hand if the skill has asked how to hold it, and the fingers closed this near.
IN_HAND = 0.04

# The hand counts as high enough if it is at most this far below where it should be.
LOW = 0.01

# Something that is this near to where it should be pushed is there already.
CLOSE_ENOUGH = 0.004

# How long the fingers stay down on something that they press.
PRESSING = 0.2

# Radians. An arm that is told to go less far than this in a tick is told to stand still.
NOTHING = 1e-6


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
        self._way_down: tuple[Pose, list[Array]] | None = None
        # What the skill has seen and not touched since, and what it has asked how to hold.
        self._seen: dict[Thing, tuple[Target, ...]] = {}
        self._asked: list[Target] = []
        self._held: Held | None = None
        self._has_held = False
        self._verdict: Result | None = None
        # For a learned skill: what its policy's numbers mean, and when its time is up.
        self._adapter = (
            Adapter.of(skill, self._robot, speed) if isinstance(skill, LearnedSkill) else None
        )
        self._until: float | None = None
        remembers = isinstance(skill, LearnedSkill) and skill.trained_on.remembers
        self._memory = standard.Memory() if remembers else None

    def handle(self, request: protocol.Request[Any]) -> Any:
        """The answer to a request. Raises Refused if it can't be done, and WorkerFailed if the run
        makes no sense any more."""
        if isinstance(request, protocol.Act):
            return self._act(request)
        self._rest()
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
                self._asked.append(request.target)
                others = self._others(request.target.position)
                return self._planner.grasp(request.target, protocol.HOVER, self._joints, others)
            case protocol.CanReach():
                return self._can_reach(request)
            case protocol.Move():
                return self._move(request)
            case protocol.PutDown():
                return self._put_down(request)
            case protocol.Push():
                return self._push(request)
            case protocol.Press():
                return self._press(request)
            case protocol.Draw():
                return self._draw(request)
            case protocol.GoHome():
                return self.go_home(request.speed)
            case protocol.WhereIsTool():
                return self._planner.kinematics.tool(self._controller.state.joints)
            case protocol.SetGripper():
                return self._grip(request.opening)
            case protocol.IsHolding():
                return self._is_holding()
            case protocol.Wait():
                return self._controller.wait(request.seconds)
            case protocol.WhatTime():
                return self._controller.passed
            case protocol.CheckSuccess():
                return self.verdict()
            case protocol.Log():
                return None  # it is told like everything else
        raise Refused("hardware_fault", f"A skill can't ask for `{type(request).__name__}` now.")

    @property
    def _joints(self) -> Array:
        """Where the arm was last told to be. Movements start here, so that they never jump."""
        return self._controller.sent.joints

    # --- What a policy asks for ---

    def _act(self, act: protocol.Act) -> protocol.Observation | None:
        """Only here, a worker says what single joints should do. It gets no names for them."""
        if self._adapter is None or not isinstance(self._skill, LearnedSkill):
            raise Refused("hardware_fault", "Only a learned skill can say what each joint does.")
        controller, now = self._controller, self._controller.state.time
        if self._until is None:
            self._until = now + self._skill.action.seconds / self._speed / pace(
                self._skill, self._robot
            )
        most = max(1, round((self._until - now) / TICK))
        try:
            self._adapter.steer(controller, act.actions, most=most)
        except NotForThisArm as error:
            raise WorkerFailed(str(error)) from None
        if controller.state.time >= self._until - TICK / 2:
            return None
        views = {role: self._look(role) for role in self._skill.model.inputs.images}
        images, state = {role: view.image for role, view in views.items()}, controller.state
        if area := self._skill.trained_on.area:  # it never sees the arm, but only its hand
            [(role, view)] = views.items()
            state = controller.at(view.time)  # or the arm would be hidden beside its place
            images = {role: self._without_arm(view, area, state)}
        if images:
            self._share(np.concatenate([image.ravel() for image in images.values()]))
        return protocol.Observation(
            state=self._adapter.state(state),
            images={role: _shape(image) for role, image in images.items()},
        )

    def _without_arm(self, view: View, area: Area, state: RobotState) -> NDArray[np.uint8]:
        assert self._adapter  # noqa: S101 - only for a policy
        hand = self._adapter.state(state)
        try:
            return standard.picture(view, area, self._robot, state.joints, hand, self._memory)
        except OSError as error:  # a sentence for the user
            raise Refused("hardware_fault", str(error)) from None

    def _rest(self) -> None:
        """A policy leaves the arm in the middle of a movement, and all else begins with one that
        stands still."""
        if self._adapter is None or self._adapter.aim is None:
            return
        self._adapter.aim, hold, before = None, self._controller.sent, None

        def moving() -> bool:
            nonlocal before
            before, last = self._controller.sent, before
            return last is None or any(
                np.abs(each.joints - hold.joints).max() > NOTHING for each in (last, before)
            )

        self._controller.steer(lambda sent: hold, moving)

    def sum_up(self) -> None:
        """What to know about a policy that would otherwise look better than it is."""
        if not self._adapter:
            return
        for times, what in (
            (self._adapter.too_fast, "a faster movement than this arm may do"),
            (self._adapter.too_far, "a place that this arm can't reach"),
        ):
            if times:
                how_often = "once" if times == 1 else f"{times} times"
                self._say(f"The model asked for {what}, {how_often}.")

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
            thing = objects.parse(description)
        except objects.UnknownThing as error:
            raise Refused("object_not_found", str(error)) from None
        if self._true_positions and self._simulation:
            found = _find_without_looking(self._simulation, thing)
        else:
            # The camera that the skill needs, or else whichever there is.
            needs = [camera.role for camera in self._skill.requires.cameras]
            role = next(iter([*needs, *self._cameras]), "front")
            found = tuple(perception.find(self._look(role), thing))
        self._seen[thing] = found
        return found

    def _others(self, *places: Sequence[float]) -> list[Target]:
        """What the skill has seen, but nothing at these places."""
        return [
            each
            for seen in self._seen.values()
            for each in seen
            if all(math.dist(each.position[:2], place[:2]) > each.size[1] / 2 for place in places)
        ]

    # --- Moving ---

    def _can_reach(self, wanted: protocol.CanReach) -> bool:
        gripper, start = min(self._controller.sent.gripper, wanted.opening), self._joints
        try:
            if wanted.above:
                there = self._planner.way_down(wanted.pose, wanted.above, start, gripper)[0]
            else:
                there = self._planner.reach(wanted.pose, start, gripper)
            self._motion(self._ways(there), 1)
        except Refused:
            return False
        return True

    def _ways(self, there: Array) -> Iterator[list[Array]]:
        """The simple ones first, beginning with one on which the hand stays up. Only if something
        is in the way there, the arm tries detours."""
        yield from sorted(self._planner.ways(self._joints, there), key=self._planner.dips)
        yield from self._planner.detours(self._joints, there, self._controller.sent.gripper)

    def _move(self, move: protocol.Move) -> None:
        if move.opening < self._controller.sent.gripper:
            self._grip(move.opening)
        gripper, start = self._controller.sent.gripper, self._joints
        if move.above:
            way = self._planner.way_down(move.pose, move.above, start, gripper)
            self._go(self._ways(way[0]), move.speed)
            # Remember it: this way down was checked before the arm went above it.
            self._way_down = (move.pose, way)
        elif move.straight:
            self._go([self._straight_to(move.pose)], move.speed)
        else:
            self._go(self._ways(self._planner.reach(move.pose, start, gripper)), move.speed)

    def _straight_to(self, pose: Pose) -> list[Array]:
        start, gripper = self._joints, self._controller.sent.gripper
        aim, way = self._way_down or (None, [])
        if aim == pose and np.abs(way[0] - start).max() < SAME_PLACE:
            return [start, *way[1:]]
        try:
            return self._planner.line(start, pose, gripper)
        except Refused:
            if not way or np.abs(way[-1] - start).max() > SAME_PLACE:
                raise
            # It has just come down here, so it can also go back up that way.
            x, y, z = pose.position
            tops = [self._planner.kinematics.tool(joints).position for joints in way]
            if math.dist(tops[0][:2], (x, y)) > STRAIGHT or z < tops[-1][2]:
                raise
            back = [joints for joints, top in zip(way, tops, strict=True) if top[2] < z][::-1]
            return [*back, *self._planner.line(back[-1], pose, gripper)[1:]]

    def _go(self, ways: Iterable[Sequence[Array]], speed: float, pace: Pace = as_asked) -> None:
        motion = self._motion(ways, speed)
        if motion.duration > self._controller.left:
            raise Refused(
                "timeout",
                f"That movement would take {motion.duration:.1f} seconds, and the run may only "
                f"last {self._controller.left:.1f} more.",
            )
        self._controller.follow(motion, pace)

    def _motion(self, ways: Iterable[Sequence[Array]], speed: float) -> Motion:
        """The first of these ways on which the arm hits nothing."""
        why: str | None = None
        for way in ways:
            motion = plan(self._planner.kinematics, way, speed * self._speed)
            times = np.arange(0, motion.duration + TICK, TICK)
            gripper = self._controller.sent.gripper
            found = (self._planner.obstacle(motion.at(time), gripper) for time in times)
            blocked = next((what for what in found if what), None)
            if blocked is None:
                return motion
            why = why or blocked
        raise Refused("collision_risk", f"The arm can't go there safely, because {why}.")

    def go_home(self, speed: float) -> None:
        self._rest()
        self._go(self._ways(self._robot.home), speed)

    # --- Longer steps ---

    def _put_down(self, wanted: protocol.PutDown) -> None:
        held = self._held
        if held is None:
            raise Refused(
                "grasp_missed",
                "The hand holds nothing that could be put down. Close it on something first, where "
                "`ctx.grasp` says.",
            )
        self._still_there()
        # Up first, so that it doesn't drag what it holds over the table or into something.
        x, y, z = self._planner.kinematics.tool(self._joints).position
        high = held.tool.position[2] + wanted.height + protocol.HOVER
        if z < high - LOW:
            self._go([self._straight_to(Pose(position=(x, y, high)))], wanted.speed)
        place, others = (wanted.x, wanted.y, wanted.height), self._others((wanted.x, wanted.y))
        gripper = self._controller.sent.gripper
        way, opening = self._planner.put_down(
            held, place, wanted.turn, self._joints, gripper, others
        )
        self._go(self._ways(way[0]), wanted.speed)
        self._still_there()
        self._go([way], wanted.speed / 2)
        self._grip(opening)
        self._go([way[::-1]], wanted.speed)

    def _still_there(self) -> None:
        if self._is_holding() is False:
            raise Refused("dropped", "The thing that it held isn't in the hand any more.")

    def _push(self, wanted: protocol.Push) -> None:
        self._needs_an_empty_hand("push")
        target, to = wanted.target, (wanted.x, wanted.y)
        if math.dist(target.position[:2], to) < CLOSE_ENOUGH:
            return
        down, on, opening = self._planner.push(target, to, self._joints)
        self._grip(opening)
        self._go(self._ways(down[0]), wanted.speed)
        self._go([down], wanted.speed)
        self._go([on], wanted.speed)
        self._go([self._up_from(on[-1])], wanted.speed)
        self._forget(target)

    def _press(self, wanted: protocol.Press) -> None:
        self._needs_an_empty_hand("press")
        down = self._planner.press(wanted.target, wanted.depth, self._joints)
        self._grip(0)
        self._go(self._ways(down[0]), wanted.speed)
        self._go([down], wanted.speed / 2)
        self._controller.wait(PRESSING)
        self._go([down[::-1]], wanted.speed)

    def _draw(self, wanted: protocol.Draw) -> None:
        gripper = self._controller.sent.gripper
        down, strokes, tip = self._planner.draw(wanted.points, wanted.pen, self._joints, gripper)
        self._go(self._ways(down[0]), wanted.speed)
        exact = Exact(tip, wanted.speed * self._speed)
        for part in (down, *strokes):  # also on its way down, or the pen lands beside the line
            self._go([part], wanted.speed, exact.along(part))
        up = self._up_from(self._joints)
        self._go([up], wanted.speed, exact.along(up))
        if self._controller.state.estimated:
            self._say("This arm can't say where it is, so nobody knows how exact the line is.")
        elif exact.gave_up:
            most = f"{exact.most * 1000:.0f} mm"
            self._say(f"This arm couldn't stay on the line. The pen was up to {most} beside it.")

    def _up_from(self, joints: Array) -> list[Array]:
        x, y, z = self._planner.kinematics.tool(joints).position
        above = Pose(position=(x, y, z + protocol.HOVER))
        return self._planner.line(joints, above, self._controller.sent.gripper)

    def _needs_an_empty_hand(self, verb: str) -> None:
        if self._held and self._is_holding() is not False:
            raise Refused("collision_risk", f"It can't {verb} while the hand holds something.")

    # --- Holding ---

    def _grip(self, opening: float) -> None:
        now = self._controller.sent
        if why := self._planner.free_to_move(now.joints, now.gripper, opening):
            verb = "open" if opening > now.gripper else "close"
            raise Refused("collision_risk", f"The gripper can't {verb} here, because {why}.")
        self._controller.grip(opening, self._robot.profile.gripper.seconds_to_close / self._speed)
        self._has_held = self._has_held or bool(self._is_holding())
        if opening > now.gripper:
            self._held = None
        elif opening < now.gripper and self._is_holding() is not False:
            tool = self._planner.kinematics.tool(now.joints)
            away = {math.dist(each.position, tool.position): each for each in self._asked}
            if away and min(away) < IN_HAND:
                target = away[min(away)]
                # An arm that can't feel where its fingers are says that they are closed.
                wide = target.size[1] / self._robot.profile.gripper.max_opening
                self._held = Held(target, tool, max(wide, self._controller.state.gripper))
                self._forget(target)

    def _forget(self, target: Target) -> None:
        """It isn't there any more."""
        thing = Thing(target.colour, target.shape)
        seen = self._seen.get(thing, ())
        self._seen[thing] = tuple(each for each in seen if each != target)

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
            self._rest()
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
        things = {
            each.name: objects.parse(f"{each.colour} {each.shape}") for each in simulation.objects
        }
        known = [
            checks.Known(
                things[each.name], each.size, each.position, now[each.name], each.name in touching
            )
            for each in simulation.objects
        ]
        touched = [things[name] for name in simulation.touched]
        pressed = [things[name] for name in simulation.pressed]
        return checks.judge(
            self._skill.success, self._params, known, touched, pressed, simulation.drawn
        )


def _shape(image: NDArray[np.uint8]) -> tuple[int, int, int]:
    height, width, channels = image.shape
    return height, width, channels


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
