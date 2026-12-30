"""`ropaca ros`: lets programs in ROS 2 see an arm, and move it if its owner allows that.

Every movement from ROS goes through the safety layer, like all others. Before anything moves, all
of it is rehearsed with the same code that would hold the arm back on the way.
"""

import contextlib
import math
import queue
import random
import threading
import time
from collections.abc import Callable, Iterator, Sequence
from contextlib import nullcontext
from dataclasses import dataclass
from pathlib import Path
from typing import Any, cast

import numpy as np
import typer

from ropaca import (
    APP_NAME,
    bridge,
    folders,
    library,
    matcher,
    own,
    protocol,
    recorder,
    registry,
    urdf,
)
from ropaca.bridge import (
    Accepted,
    Cancel,
    Done,
    Ended,
    Follow,
    Offer,
    OfferedSkill,
    Point,
    Progress,
    RunSkill,
    State,
)
from ropaca.cli import keys, real, words
from ropaca.kinematics import Kinematics, plan
from ropaca.protocol import Message, ProtocolError
from ropaca.robot import PREFIX, Robot
from ropaca.ros2 import LOOKING, Link
from ropaca.runtime import run as runtime
from ropaca.runtime.controller import Controller, Flag
from ropaca.runtime.run import (
    HOLDS_ITSELF,
    STANDS_BY_ITSELF,
    Options,
    Params,
    connected,
    switch_on,
)
from ropaca.safety import Obstacles, SafetyLayer, SafetyStop
from ropaca.safety.steps import Steps
from ropaca.schemas import FileError, LearnedSkill, Skill
from ropaca.schemas.files import visible
from ropaca.sim import Simulation
from ropaca.types import TICK, Array, Backend, JointTargets, RobotState, now

# Radians between the arm and the first point of a movement. Whoever planned it read the arm's
# position a moment ago, and an arm hangs a little below where it was told to be.
START = 0.1

ONLY_WATCH = f"ROS can only watch it. `{APP_NAME} ros --allow-moves` lets it move the arm as well."
MOVES = (
    f"Programs in ROS can move it now, through /{APP_NAME}_arm/follow_joint_trajectory\n"
    f"and /{APP_NAME}_arm/run_skill. "
    "ROS has no login, so that is everything in the same ROS network. "
    f"{APP_NAME} checks each movement before it begins, and refuses those that aren't safe."
)
NOBODY_MEASURED = (
    "The arm was told to go there. Nobody knows whether it did, because its servos don't say where "
    "they are."
)


class Trajectory:
    """What ROS asks for: a smooth curve through all points, from where the arm is now.

    If its first point is a little off, the difference fades out on the way.
    """

    def __init__(self, points: Sequence[Point], here: Array) -> None:
        times, joints = [point.time for point in points], [point.joints for point in points]
        speeds = [point.speeds for point in points if point.speeds]
        if times[0] > 0:
            times, joints = [0.0, *times], [tuple(here), *joints]
            speeds = speeds and [(0.0,) * len(here), *speeds]
        self._times, self._joints = np.array(times), np.array(joints)
        if speeds:
            self._speeds = np.array(speeds)
        else:
            self._speeds = np.zeros_like(self._joints)
            if len(times) > 2:
                self._speeds[1:-1] = np.gradient(self._joints, self._times, axis=0)[1:-1]
        self.duration = float(self._times[-1])
        self.off: Array = here - self._joints[0]

    def at(self, time: float) -> Array:
        time = min(max(time, 0.0), self.duration)
        if not self.duration:
            last: Array = self._joints[-1] + self.off
            return last
        i = min(int(np.searchsorted(self._times, time, side="right")), len(self._times) - 1) - 1
        length = self._times[i + 1] - self._times[i]
        x = (time - self._times[i]) / length
        (a, b), (u, v) = self._joints[i : i + 2], length * self._speeds[i : i + 2]
        curve: Array = a + x * (u + x * (3 * (b - a) - 2 * u - v + x * (2 * (a - b) + u + v)))
        return curve + (1 - time / self.duration) * self.off


class _Ros:
    """The connection to the bridge while the arm is on offer. Threads of its own listen and send
    where the arm is, so that nothing in ROS can hold up the arm."""

    def __init__(self, link: Link, robot: Robot) -> None:
        self._link, self._robot = link, robot
        self._speaking = threading.Lock()
        self.orders: queue.SimpleQueue[Follow | RunSkill] = queue.SimpleQueue()
        self.gone = threading.Event()
        self.latest: RobotState | None = None
        self.number = 0  # of the order that the arm carries out
        self._cancelled: set[int] = set()
        self._threads = [
            threading.Thread(target=each, daemon=True) for each in (self._listen, self._report)
        ]

    @property
    def cancelled(self) -> bool:
        return self.number in self._cancelled

    def begin(self) -> None:
        """The arm is on offer from now on."""
        self._link.settimeout(None)
        for thread in self._threads:
            thread.start()

    def close(self) -> None:
        self.gone.set()
        self._link.close()
        for thread in self._threads:
            if thread.is_alive():
                thread.join(1)

    def over(self, until: Flag) -> bool:
        """Whether this is over for good, and not only the last order."""
        self.number = 0
        return until.is_set()

    def see(self, state: RobotState) -> None:
        self.latest = state

    def tell(self, message: Message) -> None:
        with self._speaking, contextlib.suppress(OSError):  # `_listen` notices that as well
            self._link.tell(message)

    def refuse(self, code: str, why: str) -> None:
        said = visible(" ".join(why.split()))  # it may repeat what came from the network
        typer.echo(f"Refused what ROS wanted. {said}")
        self.tell(bridge.Refused(number=self.number, code=code, why=why))
        self.number = 0

    def end(self, success: bool, code: str, why: str) -> None:
        why = "ROS has cancelled it." if self.cancelled else why
        self.tell(Ended(number=self.number, success=success, code=code, why=why))
        self.number = 0

    def _listen(self) -> None:
        with contextlib.suppress(OSError, ProtocolError):
            while message := self._link.listen():
                if isinstance(message, Follow | RunSkill):
                    self.orders.put(message)
                elif isinstance(message, Cancel):
                    self._cancelled.add(message.number)
        self.gone.set()

    def _report(self) -> None:
        told = None
        while not self.gone.wait(TICK):
            if (state := self.latest) is not None and state is not told:
                joints = tuple(float(each) for each in state.joints)
                self.tell(State(joints=joints, gripper=self._robot.finger(state.gripper)))
                told = state


class _Until(Flag):
    """When the arm has to stop what it is doing."""

    def __init__(self, stop: Flag, ros: _Ros) -> None:
        self._stop, self._ros = stop, ros

    def is_set(self) -> bool:
        return self._stop.is_set() or self._ros.gone.is_set() or self._ros.cancelled


class _Seen:
    """A backend that also tells ROS where its arm is, whoever reads that."""

    def __init__(self, backend: Backend | None, see: Callable[[RobotState], None]) -> None:
        self._backend, self._see = backend, see

    def __getattr__(self, name: str) -> Any:
        return getattr(self._backend, name)

    def read(self) -> RobotState:
        state: RobotState = self.__getattr__("read")()
        self._see(state)
        return state


@dataclass
class _Job:
    """A robot skill that ROS wants, after all checks."""

    folder: Path
    skill: Skill
    params: Params


def offer(
    arm: str,
    robot: Robot,
    config: own.Config | None,
    stop: threading.Event,
    show: Callable[[Simulation], contextlib.AbstractContextManager[object]],
    *,
    moves: bool,
    speed: float,
) -> None:
    """`config` is None for a simulated arm. Raises OSError or ValueError, with a sentence."""
    if real.is_in_ros(robot):
        raise ValueError("This arm runs in ROS already, so everything there can use it.")
    mine = real.mine(robot, config) if config else None
    if mine:
        robot = mine.robot
        if robot.profile.controller.guesses and not moves:
            raise ValueError(
                "The servos of this arm don't say where they are, so there is nothing to watch. "
                f"`{APP_NAME} ros --allow-moves` lets ROS move it."
            )
    link = Link()
    ros = _Ros(link, robot)
    until, on_offer = _Until(stop, ros), False
    space = keys.pressed(lambda key: stop.set() if key == " " else None)
    with contextlib.closing(ros):
        description = urdf.write(robot, folders.data() / "ros" / robot.profile.model, speed)
        if config and moves:
            holds = real.still_holds(robot, config.port)
            typer.echo(f"\n{robot.profile.display_name} on {config.port}. This one is real.")
            typer.echo(f"Speed: at most {speed:.0%} of what the arm may do.")
            typer.echo(f"{MOVES}\n{real.stay(robot, holds=holds)}")
            real.ask_to_begin()
        with space:
            while True:
                with _holding(robot, mine, ros, show, speed, reach=moves, stop=stop) as safety:
                    if moves:
                        switch_on(safety, stop, typer.echo)
                    if not on_offer:
                        if mine and moves:
                            known = safety.read().estimated
                            typer.echo(STANDS_BY_ITSELF if known else HOLDS_ITSELF)
                        _put_on_offer(link, robot, description, moves, simulated=not mine)
                        ros.begin()
                        on_offer = True
                    job = None
                    if moves:
                        job = _obey(safety, robot, mine, ros, speed, until)
                        safety.stop()
                    else:
                        _watch(safety, until)
                if job is None:
                    break
                _run(arm, robot, mine, config, job, ros, speed, until, show)
        lost = ros.gone.is_set() and not stop.is_set()
    if lost:
        raise OSError("The bridge to ROS has ended, so the arm has stopped.")


@contextlib.contextmanager
def _holding(
    robot: Robot,
    mine: real.Mine | None,
    ros: _Ros,
    show: Callable[[Simulation], contextlib.AbstractContextManager[object]],
    speed: float,
    *,
    reach: bool,
    stop: threading.Event,
) -> Iterator[SafetyLayer]:
    """The arm itself, between two robot skills. Those connect to it on their own."""
    simulation = None if mine else Simulation(robot, ())
    backend = mine.backend if mine else simulation
    with (
        _seen(simulation, ros, show) if simulation else nullcontext(),
        connected(cast(Backend, _Seen(backend, ros.see)), robot, speed, typer.echo) as safety,
        # A simulated arm must not take the place of a real one that someone may have to stop.
        real.reachable(f"{APP_NAME} ros", safety, stop) if mine and reach else nullcontext(),
    ):
        yield safety


@contextlib.contextmanager
def _seen(
    simulation: Simulation,
    ros: _Ros,
    show: Callable[[Simulation], contextlib.AbstractContextManager[object]],
) -> Iterator[None]:
    """A simulation is as fast as the computer allows, and ROS isn't. So it gets the pace of a real
    arm, and ROS hears where it is."""
    with show(simulation):
        others, due = simulation.after_tick, now()

        def tick() -> None:
            nonlocal due
            others()
            ros.see(simulation.read())
            due = max(due + TICK, now())
            time.sleep(max(0.0, due - now()))

        simulation.after_tick = tick
        ros.see(simulation.read())
        yield


def _put_on_offer(
    link: Link, robot: Robot, description: str, moves: bool, *, simulated: bool
) -> None:
    link.ask(
        Done,
        lambda number: Offer(
            number=number,
            name=robot.profile.display_name,
            urdf=description,
            joints=tuple(joint.name for joint in robot.profile.joints),
            gripper=robot.gripper.removeprefix(PREFIX),
            estimated=robot.profile.controller.guesses and not simulated,
            simulated=simulated,
            moves=moves,
            skills=tuple(_skills()) if moves else (),
        ),
        LOOKING,
    )
    typer.echo(
        f"\n{robot.profile.display_name} is in ROS 2 {link.ros.capitalize()} now. "
        f"{MOVES if moves else ONLY_WATCH}\nCtrl+C ends this."
    )


def _skills() -> Iterator[OfferedSkill]:
    registry.look_again()  # an installed one may have been revoked
    for name in library.skills():
        with contextlib.suppress(
            library.NotFound, FileError
        ):  # whoever wants to run that one hears what is wrong
            skill = library.skill(name)[1]
            yield OfferedSkill(name=name, description=skill.description)


def _watch(safety: SafetyLayer, until: Flag) -> None:
    while not until.is_set():
        safety.read()
        time.sleep(TICK)


def _obey(
    safety: SafetyLayer,
    robot: Robot,
    mine: real.Mine | None,
    ros: _Ros,
    speed: float,
    until: Flag,
) -> _Job | None:
    """Hold still, and carry out one movement after the other. Returns when ROS wants a robot skill,
    or None if this is over."""
    steps = Steps(Obstacles(robot), speed)
    while not ros.over(until):
        # After a stop, a new one, because the old one is over for good.
        with Controller(
            safety,
            live=mine is not None,
            limit=math.inf,
            stop=until,
            on_tick=lambda state, sent: None,
        ) as controller:
            try:
                controller.rest()  # each movement begins where the arm stands still
                while True:
                    controller.steer(lambda sent: sent, ros.orders.empty)
                    order = ros.orders.get()
                    ros.number = order.number
                    if isinstance(order, Follow):
                        _follow(order, controller, steps, ros)
                    elif job := _check(order, robot, mine, ros):
                        if not mine:  # a simulated run begins at home. A real one goes there itself
                            _go_home(controller, robot, speed)
                        return job
            except (protocol.Refused, SafetyStop) as error:
                if ros.number:
                    ros.end(False, error.code, str(error))
                if isinstance(error, SafetyStop):
                    raise
    return None


def _follow(order: Follow, controller: Controller, steps: Steps, ros: _Ros) -> None:
    asked, count = len(order.points[0].joints), len(controller.sent.joints)
    if asked != count:
        ros.refuse("collision_risk", f"It is for {asked} joints, and this arm has {count}.")
        return
    trajectory = Trajectory(order.points, controller.sent.joints)
    if why := _why_not(trajectory, steps, controller.sent):
        ros.refuse("collision_risk", why)
        return
    ros.tell(Accepted(number=order.number))
    controller.follow(trajectory)
    ros.end(True, "", NOBODY_MEASURED if controller.state.estimated else "")


def _why_not(trajectory: Trajectory, steps: Steps, sent: JointTargets) -> str | None:
    """Rehearse all of it, and that the arm can stand still in the end."""
    if (off := np.abs(trajectory.off).max()) > START:
        return f"It begins {math.degrees(off):.0f} degrees away from where the arm is."
    steps.start(sent.joints, sent.gripper)
    for tick in range(1, math.ceil(trajectory.duration / TICK) + 3):
        if why := steps.take(trajectory.at(tick * TICK), sent.gripper):
            return f"{min(tick * TICK, trajectory.duration):.1f} seconds after it begins: {why}"
    return None


# --- Robot skills -----------------------------------------------------------------------------


def _check(order: RunSkill, robot: Robot, mine: real.Mine | None, ros: _Ros) -> _Job | None:
    """The same checks as in `ropaca run`, before anything moves. If one fails, ROS hears why."""
    try:
        # Everything in the network can ask for this, and a path could lead to any program.
        if library.is_path(order.skill) and not library.is_shared(order.skill):
            raise library.NotFound("ROS can only start robot skills by their name.")
        folder, skill = library.skill(order.skill)
        checks = matcher.compare(skill, runtime.planner_for(robot, skill))
    except (library.NotFound, FileError) as error:
        ros.refuse("wrong_skill", str(error))
        return None
    params = {key: order.params.get(key, option.default) for key, option in skill.params.items()}
    if unknown := order.params.keys() - params.keys():
        ros.refuse("wrong_params", f"{skill.name} has no option called {min(unknown)}.")
        return None
    for key, option in skill.params.items():
        value = params[key]
        wrong = option.check(value) if value is not None or option.required else None
        if wrong:
            missing = "It is missing." if value is None else wrong
            ros.refuse("wrong_params", f"The option {key} of {skill.name} is wrong. {missing}")
            return None
    if bad := [check for check in checks if not check.ok]:
        reasons = "; ".join(f"{check.name}: {check.text}" for check in bad)
        ros.refuse("not_compatible", f"This arm can't do {skill.name}. {reasons}.")
        return None
    if not mine and not skill.simulation.supported:
        ros.refuse("not_compatible", f"{skill.name} can't be simulated. It needs a real arm.")
        return None
    if mine and real.speed_for(skill, folder, mine) < 1:
        ros.refuse(
            "not_confirmed",
            f"This version of {skill.name} has never worked on this arm, so a person has to be "
            f"there the first time. Run `{APP_NAME} run {skill.name}` once.",
        )
        return None
    ros.tell(Accepted(number=order.number))
    return _Job(folder, skill, {key: value for key, value in params.items() if value is not None})


def _go_home(controller: Controller, robot: Robot, speed: float) -> None:
    motion = plan(Kinematics(robot), [controller.sent.joints, robot.home], speed)
    controller.follow(motion)  # if something is in the way, this ends it with the reason


def _run(
    arm: str,
    robot: Robot,
    mine: real.Mine | None,
    config: own.Config | None,
    job: _Job,
    ros: _Ros,
    speed: float,
    until: Flag,
    show: Callable[[Simulation], contextlib.AbstractContextManager[object]],
) -> None:
    def tell(text: str) -> None:
        typer.echo(f"  {text}")
        ros.tell(Progress(number=ros.number, text=text))

    typer.echo(f"\n{job.skill.name}, for ROS:")
    if mine and config:
        try:
            with real.looking(job.skill, config, mine) as eyes:
                real.still_there(eyes, mine, typer.echo, ask=False)  # who asked isn't here
                ended = runtime.perform(
                    arm,
                    robot,
                    job.folder,
                    job.skill,
                    job.params,
                    Options(speed=speed, calibration=mine.calibration, simulated=mine.simulated),
                    cast(Backend, _Seen(mine.backend, ros.see)),
                    eyes,
                    say=tell,
                    stop=until,
                )
        except typer.Exit:  # the reason is in this terminal already
            ros.end(False, "hardware_fault", f"Its camera isn't ready. `{APP_NAME} ros` says why.")
            return
    else:
        ended = runtime.simulate(
            arm,
            robot,
            job.folder,
            job.skill,
            job.params,
            Options(seed=random.randrange(1_000_000), speed=speed),  # noqa: S311
            say=tell,
            show=lambda simulation: _seen(simulation, ros, show),
            stop=until,
        )
    recorder.tidy()
    typer.echo(words.ending(ended))
    result = ended.result or protocol.Result(success=False, message="It never ended.")
    code: str = result.code or ""
    notes = [result.message or "It worked."]
    if result.success is None:  # nobody can answer a question inside a ROS action
        code, notes = "unknown", [*notes, "The arm can't tell whether it worked, so please look."]
    if ended.simulated:
        notes.insert(0, "In simulation:")
        if isinstance(job.skill, LearnedSkill):
            notes.append(real.SIMULATION_WAITS)
    if ended.estimated:
        notes.append(NOBODY_MEASURED)
    ros.end(result.success is True, code, " ".join(notes))
