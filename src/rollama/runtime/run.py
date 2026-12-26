"""Runs a skill from start to finish on a simulated arm, and writes down what happens."""

import contextlib
import math
import random
import threading
import time
import traceback
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from rollama import APP_NAME, __version__, library, protocol
from rollama.kinematics import Kinematics
from rollama.objects import COLOURS
from rollama.protocol import (
    HOVER,
    ParamValue,
    Refused,
    Result,
    RobotFacts,
    SceneObject,
    Spot,
    Target,
)
from rollama.recorder import Recording, Run
from rollama.robot import Robot
from rollama.runtime.controller import Controller, Flag
from rollama.runtime.planner import TILT, Planner
from rollama.runtime.session import Session
from rollama.runtime.worker import Worker, WorkerFailed
from rollama.safety import Obstacles, SafetyLayer, SafetyStop
from rollama.schemas import Skill
from rollama.schemas.skill import Region
from rollama.sim import Simulation
from rollama.types import Array, JointTargets

# Between two things on the table, so that open fingers fit in between.
ROOM = 0.07

# How many places to try before giving up.
TRIES = 300

# Seconds that a skill has to set the table. Usually it needs less than one.
LAYING = 30.0

# How long things get to come to rest before the skill begins, and how far they may move meanwhile.
SETTLING, STAYS = 0.3, 0.005

# After a run, the arm goes home gently.
HOMEWARD = 0.4


@dataclass(frozen=True)
class Options:
    seed: int = 0
    speed: float = 1.0  # caps every movement
    true_positions: bool = False  # tell the skill where things are, and don't use a camera
    test: datetime | None = None  # when the test began that this is a trial of


def planner_for(robot: Robot, skill: Skill) -> Planner:
    region = skill.requires.region
    tilt = region.tilt_tolerance if region else TILT
    return Planner(robot, Kinematics(robot), Obstacles(robot), tilt)


def simulate(
    arm: str,
    robot: Robot,
    folder: Path,
    skill: Skill,
    params: Mapping[str, ParamValue],
    options: Options,
    *,
    say: Callable[[str], None] = lambda text: None,
    show: Callable[[Simulation], contextlib.AbstractContextManager[Any]] = contextlib.nullcontext,
    stop: Flag | None = None,
) -> Run:
    """Run the skill in `folder`. `say` gets a sentence whenever something happens.

    `show` is for people who want to watch, and setting `stop` ends the run at once.
    """
    stop = stop or threading.Event()
    recording = Recording(
        Run(
            started=datetime.now(UTC),
            rollama=__version__,
            skill=skill.name,
            skill_version=skill.version,
            skill_hash=library.fingerprint(folder),
            arm=arm,
            arm_name=robot.profile.display_name,
            arm_model=robot.profile.model,
            profile_version=robot.profile.profile_version,
            simulated=True,
            seed=options.seed,
            speed=options.speed,
            params=dict(params),
            true_positions=options.true_positions,
            test=options.test,
        ),
        robot.joints,
    )

    def tell(text: str) -> None:
        recording.say(text)
        say(text)

    planner = planner_for(robot, skill)
    things: Sequence[SceneObject] = ()
    seconds, trace, tried = 0.0, "", False
    try:
        with Worker(folder) as worker:
            worker.hello()
            things = _set_the_table(worker, planner, skill, params, options.seed, stop)
            simulation = Simulation(robot, things, seed=options.seed)
            safety = SafetyLayer(simulation, robot, speed=options.speed, on_event=tell)
            try:
                safety.connect()
                with show(simulation):
                    safety.enable()
                    with Controller(
                        safety,
                        live=False,
                        limit=skill.success.timeout_s,
                        stop=stop,
                        on_tick=recording.tick,
                    ) as controller:
                        session = Session(
                            planner,
                            controller,
                            simulation.cameras,
                            skill,
                            speed=options.speed,
                            share=worker.share,
                            say=tell,
                            simulation=simulation,
                            true_positions=options.true_positions,
                        )
                        controller.wait(SETTLING)
                        _nothing_moves_by_itself(simulation)
                        began = controller.state.time
                        job = protocol.RunSkill(
                            params=dict(params), robot=_facts(planner, simulation)
                        )
                        tried = True
                        result, trace = _perform(worker, job, session, controller)
                        seconds = controller.state.time - began
                        # The gripper stays as the skill left it, so that nothing falls.
                        with contextlib.suppress(Refused, SafetyStop):
                            session.go_home(HOMEWARD)
                        safety.stop()
            finally:
                safety.disconnect()
    except (Refused, SafetyStop) as error:
        result = Result(success=False, code=error.code, message=str(error))
    except WorkerFailed as error:
        result = Result(success=False, message=str(error))
    except Exception as error:  # written down like every other ending, and a test goes on
        why = f"{APP_NAME} itself made a mistake. {type(error).__name__}: {error}"
        result, trace = Result(success=False, message=why), traceback.format_exc()
    # If the skill never got its turn, this says nothing about how well it works.
    invalid = "" if tried else f"It never started. {result.message}"
    return recording.finish(result, seconds, trace, things, invalid)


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
    worker: Worker, job: protocol.RunSkill, session: Session, controller: Controller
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
    message = f"The skill has a mistake in its own code. {ending.error}"
    return Result(success=False, message=message), ending.trace


def _facts(planner: Planner, simulation: Simulation) -> RobotFacts:
    profile = planner.robot.profile
    return RobotFacts(
        name=profile.display_name,
        joints=len(profile.joints),
        reach=planner.kinematics.furthest(),
        max_opening=profile.gripper.max_opening,
        payload=profile.limits.payload,
        cameras=tuple(simulation.cameras),
        simulated=True,
    )


def _set_the_table(
    worker: Worker,
    planner: Planner,
    skill: Skill,
    params: Mapping[str, ParamValue],
    seed: int,
    stop: Flag,
) -> tuple[SceneObject, ...]:
    region = skill.requires.region or _anywhere(planner)
    chance = random.Random(seed)  # noqa: S311 - it has to repeat, not to be secret
    taken: list[Spot] = []

    def answer(request: protocol.Request[Any]) -> Spot:
        if not isinstance(request, protocol.FindSpot):
            raise Refused("hardware_fault", "While it sets the table, a skill can't use the arm.")
        for _ in range(TRIES):
            check()
            spot = _random_spot(chance, region)
            room = (math.dist((spot.x, spot.y), (other.x, other.y)) for other in taken)
            if all(distance > ROOM for distance in room) and _usable(planner, spot, request.size):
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


def _usable(planner: Planner, spot: Spot, size: protocol.Vector) -> bool:
    """Whether the arm can pick up a thing of this size there."""
    target = Target(
        colour=COLOURS[0],
        shape="block" if size[0] > size[1] else "cube",
        position=(spot.x, spot.y, size[2] / 2),
        size=size,
        turn=spot.turn,
    )
    home = planner.robot.home
    try:
        grasp = planner.grasp(target, HOVER, home)
        planner.way_down(grasp.pose, HOVER, home, gripper=1)
    except Refused:
        return False
    return True
