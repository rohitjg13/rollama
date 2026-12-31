"""Runs a skill from start to finish, and writes down what happens."""

import contextlib
import math
import random
import threading
import time
import traceback
from collections.abc import Callable, Iterable, Iterator, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from ropaca import APP_NAME, __version__, learned, library, protocol
from ropaca.adapter import pace
from ropaca.kinematics import Kinematics
from ropaca.objects import COLOURS
from ropaca.protocol import (
    HOVER,
    ParamValue,
    Refused,
    Result,
    RobotFacts,
    SceneObject,
    Spot,
    Target,
)
from ropaca.recorder import Final, Recording, Run
from ropaca.robot import Robot
from ropaca.runtime.controller import Controller, Flag, Hangs
from ropaca.runtime.planner import TILT, Planner
from ropaca.runtime.session import Session
from ropaca.runtime.story import where_things_are
from ropaca.runtime.worker import Worker, WorkerFailed
from ropaca.safety import Obstacles, SafetyLayer, SafetyStop
from ropaca.schemas import LearnedSkill, Skill
from ropaca.schemas.files import visible
from ropaca.schemas.skill import Region
from ropaca.sim import Simulation
from ropaca.types import Array, Backend, Camera, JointTargets, RobotState, ignore, now

type Params = Mapping[str, ParamValue]

# Between two things on the table, so that open fingers fit in between.
ROOM = 0.07

# How many places to try before giving up.
TRIES = 300

# Seconds that a skill has to set the table. Usually it needs less than one.
LAYING = 30.0

# Seconds that a learned skill's model has to get ready. PyTorch alone can take a while on a
# computer that hasn't used it for some time.
LOADING = 180.0
# As people know them.
DEVICES = {"cuda": "the NVIDIA GPU", "mps": "the Apple GPU", "cpu": "the processor"}

# The arm stands still while the model thinks. How long that may take, as a part of how long the arm
# then moves, before ropaca warns and before it refuses. Both are guesses, as no real arm has run
# such a skill yet.
SLOW, TOO_SLOW = 0.25, 1.0

# How long things get to come to rest before the skill begins, and how far they may move meanwhile.
SETTLING, STAYS = 0.3, 0.005

# After a run, and before one on a real arm, the arm goes home gently.
HOMEWARD = 0.4
# Seconds that a real arm may take for that, from wherever someone left it.
HOMING = 120.0

# Before a hobby servo is switched on, someone needs some seconds to see which one it is, and to get
# out of its way.
WARNING = 2.0
# A limp arm has to be held until its motors do that. Then someone needs some seconds to let go.
HOLDS_ITSELF = "The arm holds itself now. Let go of it, and step back."
LETTING_GO = 3
# One that can't say where it is may jump, so it leans on something soft instead.
STANDS_BY_ITSELF = (
    "The arm holds itself now. If it leans on something, pull that out from the side."
)
PULLING_OUT = 10


@dataclass(frozen=True)
class Options:
    seed: int = 0
    speed: float = 1.0  # caps every movement
    true_positions: bool = False  # tell the skill where things are, and don't use a camera
    test: datetime | None = None  # when the test began that this is a trial of
    final: Final | None = None
    calibration: str = ""  # a fingerprint of a real arm's, to tell its runs apart from others'
    simulated: bool = False  # it isn't ropaca that simulates the arm, but ROS
    device: str | None = None  # what runs a learned skill's model. The fastest one if left out


def planner_for(robot: Robot, skill: Skill | None) -> Planner:
    region = skill.requires.region if skill else None
    tilt = region.tilt_tolerance if region else TILT
    return Planner(robot, Kinematics(robot), Obstacles(robot), tilt)


def planners_for(robot: Robot) -> Callable[[Skill | None], Planner]:
    """The same for many skills that are only compared. A planner remembers where the arm can work,
    and most skills ask for the same places."""
    made: dict[float, Planner] = {}

    def planner(skill: Skill | None) -> Planner:
        new = planner_for(robot, skill)
        return made.setdefault(new.tilt, new)

    return planner


def simulate(
    arm: str,
    robot: Robot,
    folder: Path,
    skill: Skill,
    params: Params,
    options: Options,
    *,
    say: Callable[[str], None] = lambda text: None,
    show: Callable[[Simulation], contextlib.AbstractContextManager[Any]] = contextlib.nullcontext,
    stop: Flag | None = None,
) -> Run:
    """Run the skill in `folder` on a simulated arm. `say` gets a sentence whenever something
    happens.

    `show` is for people who want to watch, and setting `stop` ends the run at once.
    """
    stop = stop or threading.Event()
    planner = planner_for(robot, skill)

    def attempt(ending: _Ending, recording: Recording, tell: Callable[[str], None]) -> None:
        # A process of its own for the scene, so that nothing in the skill's knows where things are.
        with _worker(folder, skill) as worker, Worker(folder) as scene:
            scene.hello()
            ending.objects = _set_the_table(scene, planner, skill, params, options.seed, stop)
            _get_ready(worker, folder, skill, options, tell, stop, waits=True)
            # What a policy knows of the table has to look as it did in its training.
            area = skill.trained_on.area if isinstance(skill, LearnedSkill) else None
            simulation = Simulation(robot, ending.objects, seed=options.seed, area=area)
            safety = SafetyLayer(simulation, robot, speed=options.speed, on_event=tell)
            try:
                safety.connect()
                with show(simulation):
                    safety.enable()
                    with Controller(
                        safety,
                        live=False,
                        limit=skill.success.timeout_s / options.speed / pace(skill, robot),
                        stop=stop,
                        on_tick=recording.tick,
                    ) as controller:
                        session = Session(
                            planner,
                            controller,
                            simulation.cameras,
                            skill,
                            params,
                            speed=options.speed,
                            share=worker.share,
                            say=tell,
                            simulation=simulation,
                            true_positions=options.true_positions,
                        )
                        controller.wait(SETTLING)
                        _nothing_moves_by_itself(simulation)
                        if session.nothing_to_do():
                            raise WorkerFailed("Everything is already as it should be in the end.")
                        facts = _facts(planner, simulation.cameras, simulated=True)

                        def look() -> None:
                            if where := where_things_are(ending.objects, simulation.truth()):
                                recording.say(where)

                        job = _job(skill, params, facts)
                        _let_it_try(ending, worker, job, session, controller, look)
                        safety.stop()
            finally:
                safety.disconnect()

    run = _new_run(arm, robot, folder, skill, params, options, simulated=True)
    return _write_down(Recording(run, robot.joints), say, attempt)


def perform(
    arm: str,
    robot: Robot,
    folder: Path,
    skill: Skill,
    params: Params,
    options: Options,
    backend: Backend,
    cameras: Mapping[str, Camera],
    *,
    objects: tuple[SceneObject, ...] = (),
    limp: bool = False,
    say: Callable[[str], None] = lambda text: None,
    stop: Flag,
    reachable: Callable[
        [SafetyLayer], contextlib.AbstractContextManager[Any]
    ] = contextlib.nullcontext,
) -> Run:
    """Run the skill in `folder` on a real arm. It goes home first, wherever it stands.

    `objects` is what someone has put on the table. If the arm may be `limp`, someone holds it, and
    gets time to let go. `reachable` is for others who may want to stop the arm while this runs.
    """
    planner = planner_for(robot, skill)

    def attempt(ending: _Ending, recording: Recording, tell: Callable[[str], None]) -> None:
        def moving(limit: float, on_tick: Callable[[RobotState, JointTargets], None]) -> Controller:
            return Controller(safety, live=True, limit=limit, stop=stop, on_tick=on_tick)

        def session(controller: Controller) -> Session:
            return Session(
                planner,
                controller,
                cameras,
                skill,
                params,
                speed=options.speed,
                share=worker.share,
                say=tell,
            )

        ending.objects = objects
        # Whoever wants to stop it can do so from the beginning, and not only once it moves.
        with (
            connected(backend, robot, options.speed, tell) as safety,
            reachable(safety),
            _worker(folder, skill) as worker,
        ):
            _get_ready(worker, folder, skill, options, tell, stop, waits=False)
            switch_on(safety, stop, tell)
            # Not written down, so that a replay can begin where the skill does.
            with moving(HOMING, lambda state, sent: None) as controller:
                if limp:
                    step_back(controller, tell)
                session(controller).go_home(HOMEWARD)
            tell("Went home, to begin from there.")
            # Its author measured the time at full speed.
            limit = skill.success.timeout_s / options.speed / pace(skill, robot)
            with moving(limit, recording.tick) as controller:
                facts = _facts(planner, cameras, simulated=options.simulated)
                job = _job(skill, params, facts)
                _let_it_try(ending, worker, job, session(controller), controller)
            safety.stop()

    run = _new_run(arm, robot, folder, skill, params, options, simulated=options.simulated)
    return _write_down(Recording(run, robot.joints, start=now()), say, attempt)


def lay_out(
    robot: Robot, folder: Path, skill: Skill, params: Params, seeds: Iterable[int], stop: Flag
) -> list[tuple[SceneObject, ...]]:
    """What is on the table in the scenes with these seeds, and where. Without a simulation, a
    person can put it there. Raises Refused or WorkerFailed."""
    if not skill.simulation.scene:
        return [() for _ in seeds]
    planner = planner_for(robot, skill)
    with Worker(folder) as worker:
        worker.hello()
        return [_set_the_table(worker, planner, skill, params, seed, stop) for seed in seeds]


def let_go(
    backend: Backend,
    robot: Robot,
    *,
    say: Callable[[str], None],
    stop: Flag,
    reachable: Callable[
        [SafetyLayer], contextlib.AbstractContextManager[Any]
    ] = contextlib.nullcontext,
) -> None:
    """Open the gripper, wherever the arm is. Raises Refused or SafetyStop."""
    with connected(backend, robot, HOMEWARD, say) as safety, reachable(safety):
        switch_on(safety, stop, say)
        with Controller(
            safety, live=True, limit=HOMING, stop=stop, on_tick=lambda state, sent: None
        ) as controller:
            controller.grip(1, robot.profile.gripper.seconds_to_close / HOMEWARD)


def step_back(controller: Controller, say: Callable[[str], None]) -> None:
    """Give someone time to let go of an arm that was limp."""
    if controller.state.estimated:
        what, seconds = STANDS_BY_ITSELF, PULLING_OUT
    else:
        what, seconds = HOLDS_ITSELF, LETTING_GO
    say(f"{what} It moves in {seconds} seconds.")
    controller.wait(seconds)


def switch_on(safety: SafetyLayer, stop: Flag, say: Callable[[str], None]) -> None:
    """Unless someone has already said stop. Raises Refused or SafetyStop."""
    if stop.is_set():
        raise Refused("stopped_by_user", "You stopped it.")

    def warn(part: str) -> None:
        say(f"The {part} comes next. It can jump.")
        until = now() + WARNING
        while now() < until:
            if stop.is_set():
                raise SafetyStop("stopped_by_user", "You stopped it.")
            time.sleep(0.02)

    # A servo that knows where it is stays there.
    safety.enable(warn if safety.read().estimated else ignore)


@contextlib.contextmanager
def connected(
    backend: Backend, robot: Robot, speed: float, say: Callable[[str], None]
) -> Iterator[SafetyLayer]:
    """An arm whose motors are still off. In the end it is disconnected, whatever happens."""
    safety = SafetyLayer(backend, robot, speed=speed, on_event=say)
    try:
        safety.connect()
        yield safety
    except Hangs:
        raise  # disconnecting would wait for the driver too, and the user has to hear this now
    except BaseException:
        safety.disconnect()
        raise
    else:
        safety.disconnect()


@dataclass
class _Ending:
    result: Result
    seconds: float = 0
    trace: str = ""
    objects: tuple[SceneObject, ...] = ()
    tried: bool = False  # whether the skill got its turn


def _new_run(
    arm: str,
    robot: Robot,
    folder: Path,
    skill: Skill,
    params: Params,
    options: Options,
    *,
    simulated: bool,
) -> Run:
    return Run(
        started=datetime.now(UTC),
        ropaca=__version__,
        skill=skill.name,
        skill_version=skill.version,
        skill_hash=library.fingerprint(folder),
        arm=arm,
        arm_name=robot.profile.display_name,
        arm_model=robot.profile.model,
        profile_version=robot.profile.profile_version,
        profile_hash=library.arm_fingerprint(robot),
        simulated=simulated,
        estimated=not simulated and robot.profile.controller.guesses,
        seed=options.seed,
        speed=options.speed,
        params=dict(params),
        true_positions=options.true_positions,
        test=options.test,
        final=options.final,
        calibration=options.calibration,
    )


def _write_down(
    recording: Recording,
    say: Callable[[str], None],
    attempt: Callable[[_Ending, Recording, Callable[[str], None]], None],
) -> Run:
    """Record how an attempt went, however it ends."""

    def tell(text: str) -> None:
        text = visible(text)
        recording.say(text)
        with contextlib.suppress(OSError):  # the terminal was closed, which must not end a run
            say(text)

    ending = _Ending(Result(success=False))
    try:
        attempt(ending, recording, tell)
    except (Refused, SafetyStop) as error:
        ending.result = Result(success=False, code=error.code, message=str(error))
    except WorkerFailed as error:
        ending.result = Result(success=False, message=str(error))
    except Exception as error:  # written down like every other ending, and a test goes on
        why = f"{APP_NAME} itself made a mistake. {type(error).__name__}: {error}"
        ending.result, ending.trace = Result(success=False, message=why), traceback.format_exc()
    message = visible(ending.result.message)
    ending.result = ending.result.model_copy(update={"message": message})
    ending.trace = visible(ending.trace)
    # If the skill never got its turn, this says nothing about how well it works.
    invalid = "" if ending.tried else f"It never started. {ending.result.message}"
    return recording.finish(ending.result, ending.seconds, ending.trace, ending.objects, invalid)


def _let_it_try(
    ending: _Ending,
    worker: Worker,
    job: protocol.RunSkill | protocol.RunPolicy,
    session: Session,
    controller: Controller,
    look: Callable[[], None] = lambda: None,
) -> None:
    """`look` is called when the skill has ended, before the arm goes home."""
    began, ending.tried = controller.state.time, True
    ending.result, ending.trace = _perform(worker, job, session, controller)
    ending.seconds = controller.state.time - began
    session.sum_up()
    look()
    # The gripper stays as the skill left it, so that nothing falls.
    with contextlib.suppress(Refused, SafetyStop):
        session.go_home(HOMEWARD)


def replay(
    run: Run,
    robot: Robot,
    targets: Array,
    *,
    show: Callable[[Simulation], contextlib.AbstractContextManager[Any]] = contextlib.nullcontext,
    stop: Flag | None = None,
) -> dict[str, protocol.Pose]:
    """Do the same again, and say where everything ended up."""
    simulation = Simulation(robot, run.objects, seed=run.seed)
    safety = SafetyLayer(simulation, robot, speed=run.speed)
    try:
        safety.connect()
        with show(simulation):
            safety.enable()
            for row in targets:
                if stop and stop.is_set():
                    break
                safety.send(JointTargets(row[:-1], float(row[-1])))
            safety.stop()
            return simulation.truth()
    finally:
        safety.disconnect()


def _perform(
    worker: Worker,
    job: protocol.RunSkill | protocol.RunPolicy,
    session: Session,
    controller: Controller,
) -> tuple[Result, str]:
    """How it went, and where the skill's own code went wrong if it did."""
    try:
        ending = worker.do(job, session.handle, check=controller.check)
        if isinstance(ending, protocol.SkillFinished):
            result = ending.result
            # A skill may say that it failed. Whether it worked isn't for the skill to say.
            return (session.verdict() if result.success else result), ""
    except (Refused, SafetyStop) as error:
        return Result(success=False, code=error.code, message=str(error)), ""
    except WorkerFailed as error:
        return Result(success=False, message=str(error)), ""
    assert isinstance(ending, protocol.Crashed)  # noqa: S101
    if isinstance(job, protocol.RunPolicy):
        return Result(success=False, message=f"The model failed. {ending.error}"), ending.trace
    message = f"The skill has a mistake in its own code. {ending.error}"
    return Result(success=False, message=message), ending.trace


def _worker(folder: Path, skill: Skill) -> Worker:
    learns = isinstance(skill, LearnedSkill)
    return Worker(folder, learned.python()) if learns else Worker(folder)


def _get_ready(
    worker: Worker,
    folder: Path,
    skill: Skill,
    options: Options,
    tell: Callable[[str], None],
    stop: Flag,
    *,
    waits: bool,
) -> None:
    """Before anything moves. A simulation `waits` for the model, and a real arm's world doesn't.
    Raises Refused or WorkerFailed."""
    if not isinstance(skill, LearnedSkill):
        worker.hello()
        return
    tell("Loading the model.")

    def check() -> None:
        if stop.is_set():
            raise Refused("stopped_by_user", "You stopped it.")

    def refuse(request: protocol.Request[Any]) -> None:
        raise Refused("hardware_fault", "While its model loads, a skill can't use the arm.")

    worker.hello(LOADING, check)
    policy = skill.model
    job = protocol.LoadPolicy(
        folder=str(learned.weights(folder, policy.weights)),
        images=policy.inputs.images,
        state=len(policy.inputs.state),
        action=len(policy.outputs.action),
        device=options.device,
    )
    ending = worker.do(job, refuse, LOADING, check)
    if not isinstance(ending, protocol.PolicyReady):
        why = ending.error if isinstance(ending, protocol.Crashed) else "It gave up."
        raise WorkerFailed(f"The model can't be loaded. {why}")
    where = DEVICES.get(ending.device, ending.device)
    thinks, moves = max(ending.seconds), ending.actions / (skill.action.rate_hz * options.speed)
    tell(
        f"It runs on {where}, and thinks for up to {thinks:.2f} seconds after every {moves:.2f} "
        "seconds of movement."
    )
    if waits:
        refused = f" {APP_NAME} would refuse a real arm that." if thinks > TOO_SLOW * moves else ""
        tell(f"The simulation waits for it. A real arm would stand still meanwhile.{refused}")
    elif thinks > TOO_SLOW * moves:
        raise WorkerFailed(
            "That is too slow, because the arm would stand still for longer than it moves. Close "
            "other programs, choose another `--device`, or use a computer with a faster GPU."
        )
    elif thinks > SLOW * moves:
        tell("That is slow. The arm stands still each time, and what it sees may change meanwhile.")


def _job(skill: Skill, params: Params, facts: RobotFacts) -> protocol.RunSkill | protocol.RunPolicy:
    if isinstance(skill, LearnedSkill):
        return protocol.RunPolicy()
    return protocol.RunSkill(params=dict(params), robot=facts)


def _facts(planner: Planner, cameras: Iterable[str], *, simulated: bool) -> RobotFacts:
    profile = planner.robot.profile
    return RobotFacts(
        name=profile.display_name,
        joints=len(profile.joints),
        reach=planner.kinematics.furthest(),
        max_opening=profile.gripper.max_opening,
        payload=profile.limits.payload,
        cameras=tuple(cameras),
        simulated=simulated,
    )


def _set_the_table(
    worker: Worker,
    planner: Planner,
    skill: Skill,
    params: Params,
    seed: int,
    stop: Flag,
) -> tuple[SceneObject, ...]:
    region = skill.requires.region or _anywhere(planner)
    chance = random.Random(seed)  # noqa: S311 - it has to repeat, not to be secret
    taken: list[Spot] = []

    def answer(request: protocol.Request[Any]) -> Spot:
        if not isinstance(request, protocol.FindSpot):
            raise Refused("hardware_fault", "While it sets the table, a skill can't use the arm.")
        if request.at:
            taken.append(request.at)
            return request.at
        for _ in range(TRIES):
            check()
            spot = _random_spot(chance, region)
            room = (math.dist((spot.x, spot.y), (other.x, other.y)) for other in taken)
            if all(distance > ROOM for distance in room) and _usable(planner, spot, request):
                taken.append(spot)
                return spot
        raise Refused("out_of_reach", "There is no place left on the table that this arm can use.")

    deadline = time.monotonic() + LAYING

    def check() -> None:
        if stop.is_set():
            raise Refused("stopped_by_user", "You stopped it.")
        if time.monotonic() > deadline:
            raise WorkerFailed(f"The skill's scene wasn't ready after {LAYING:g} seconds.")

    job = protocol.BuildScene(file=skill.simulation.scene or "", seed=seed, params=dict(params))
    ending = worker.do(job, answer, check=check)
    if isinstance(ending, protocol.Crashed):
        raise WorkerFailed(f"The skill couldn't set the table. {ending.error}")
    if isinstance(ending, protocol.SkillFinished):  # it was refused something
        if ending.result.code is None:
            raise WorkerFailed("The skill's process ended something else than its job.")
        raise Refused(ending.result.code, ending.result.message)
    assert isinstance(ending, protocol.SceneBuilt)  # noqa: S101
    return ending.objects


def _nothing_moves_by_itself(simulation: Simulation) -> None:
    """Things that begin inside the table or each other fly out, and would count as lifted."""
    now = simulation.truth()
    for thing in simulation.objects:
        if math.dist(now[thing.name].position, thing.position) > STAYS:
            raise WorkerFailed(f"The {thing.name} doesn't stay where the skill's scene puts it.")


def _anywhere(planner: Planner) -> Region:
    reach = planner.kinematics.furthest() * 1000
    return Region(
        shape="table_arc", radius_mm=(reach / 4, reach), height_mm=(0, 100), approach="down"
    )


def _random_spot(chance: random.Random, region: Region) -> Spot:
    near, far = region.radius
    distance = math.sqrt(chance.uniform(near**2, far**2))  # so that no bit of table is favoured
    angle = chance.uniform(*region.angle)
    return Spot(
        x=distance * math.cos(angle),
        y=distance * math.sin(angle),
        turn=chance.uniform(-math.pi, math.pi),
    )


def _usable(planner: Planner, spot: Spot, wanted: protocol.FindSpot) -> bool:
    """Whether the arm can pick up a thing like this there. A button, it has to be able to press."""
    target = Target(
        colour=COLOURS[0],
        shape=wanted.shape,
        position=(spot.x, spot.y, wanted.size[2] / 2),
        size=wanted.size,
        turn=spot.turn,
    )
    home = planner.robot.home
    try:
        if wanted.shape == "button":
            planner.press(target, 0, home)
            return True
        grasp = planner.grasp(target, HOVER, home)
        planner.way_down(grasp.pose, HOVER, home, gripper=1)
    except Refused:
        return False
    return True
