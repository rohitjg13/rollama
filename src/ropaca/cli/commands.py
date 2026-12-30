"""What each command does. See `cli/__init__.py` for its options."""

import contextlib
import functools
import itertools
import math
import multiprocessing
import os
import random
import signal
import sys
import threading
import time
from collections.abc import Callable, Iterator, Mapping
from concurrent.futures import CancelledError, ProcessPoolExecutor, wait
from datetime import UTC, datetime
from multiprocessing.synchronize import Event
from pathlib import Path
from typing import Annotated, Any

import numpy as np
import typer
from numpy.typing import NDArray

from ropaca import APP_NAME, folders, library, matcher, own, recorder, registry, sharing, template
from ropaca import doctor as ropaca_doctor
from ropaca.cli import (
    ROADMAP,
    Arm,
    Device,
    Headless,
    Json,
    Paper,
    Sim,
    Yes,
    approving,
    fetching,
    keys,
    real,
    starting,
    steering,
    wizard,
    words,
)
from ropaca.cli import trials as by_hand
from ropaca.library import NotFound
from ropaca.matcher import Level, Trials
from ropaca.perception import pictures
from ropaca.protocol import ParamValue, Refused, Result
from ropaca.recorder import Run, Unreadable
from ropaca.robot import Robot
from ropaca.runtime import run as runtime
from ropaca.runtime.planner import Planner
from ropaca.runtime.run import Options
from ropaca.safety import NO_REACTION, SafetyStop
from ropaca.schemas import FileError, LearnedSkill, Skill
from ropaca.sim import Simulation
from ropaca.types import TICK

type Params = Mapping[str, ParamValue]
type Show = Callable[[Simulation], contextlib.AbstractContextManager[Any]]

USUAL = "so101"
HOMEMADE = "homemade"
IN_ROS = "ros2"  # so does this
ADD_YOUR_ARM = f"What it has to be like: {wizard.FILES}/docs/add-your-arm.md"
WHICH_ARM = """
Which arm do you have?

  1  an SO-101, with smart servos that say where they are
  2  a homemade one, with hobby servos on an ESP32 board
  3  one that runs in ROS 2, with ros2_control
"""
FRAMES = 10  # a second, in a clip
GUIDE = f"https://github.com/rohitjg13/{APP_NAME}/blob/main/docs/first-skill.md"
ARM_VARIABLE = f"{APP_NAME.upper()}_ARM"

# Seconds that a stop gets before a second Ctrl+C may end the whole program.
AGAIN = 2.0

# What `ropaca demo` shows, with the seed that sets the table.
DEMO: tuple[tuple[str, Params, int], ...] = (
    ("wave", {"times": 2, "speed": 1.0}, 0),
    ("pick-cube", {"object": "red cube", "speed": 1.0}, 1),
    ("pick-cube", {"object": "blue cube", "speed": 1.0}, 2),
)

Seed = Annotated[
    int | None, typer.Option(help="The same seed always gives the same scene. Random if left out.")
]


def run(
    name: str,
    folder: Path,
    skill: Skill,
    params: Params,
    *,
    arm: Arm = None,
    sim: Sim = False,
    seed: Seed = None,
    headless: Headless = False,
    quiet: Annotated[bool, typer.Option("--quiet", help="Only print how it ended.")] = False,
    device: Device = None,
    yes: Yes = False,
    json: Json = False,
) -> None:
    say: Callable[[str], None] = _nothing if quiet or json else typer.echo
    arm = which(arm)
    robot = _arm(arm)
    config = _config()
    if config and config.arm == arm and not sim:
        if seed is not None:
            raise words.stop("Only a simulation has a seed. Add --sim.", words.WRONG_USAGE)
        mine = real.mine(robot, config)
        # Whoever starts a real arm has to see what happens, whatever the output is for.
        loud = functools.partial(typer.echo, err=say is _nothing)
        level = _refuse_unless_it_fits(skill, folder, mine.robot, loud, real_arm=True)
        fetching.get(folder, skill, yes=yes)
        with stoppable(real=True) as stop:
            ended = real.run(arm, mine, folder, skill, params, config, level, loud, stop, device)
        lost = ended.result and NO_REACTION in ended.result.message
        after = "" if lost else real.how_to_let_go(robot)
    else:
        _refuse_unless_it_can_be_simulated(skill)
        _refuse_unless_it_fits(skill, folder, robot, say, real_arm=False)
        fetching.get(folder, skill, yes=yes)
        seed = random.randrange(1_000_000) if seed is None else seed  # noqa: S311
        missing = robot.profile.display_name if config else "arm"
        why = "." if sim else f", because no real {missing} is set up."
        say(f"\nThis is a simulation{why} Its seed is {seed}.")
        with stoppable() as stop, live(not (headless or json), say) as show:
            ended = runtime.simulate(
                arm,
                robot,
                folder,
                skill,
                params,
                Options(seed=seed, device=device),
                say=lambda text: say(f"  {text}"),
                show=show,
                stop=stop,
            )
        after = _only_simulated(skill, folder, robot)
    recorder.tidy()
    if json:
        typer.echo(ended.model_dump_json(indent=1))
    else:
        say("")
        in_simulation = quiet and ended.simulated
        told = say is not _nothing or not ended.simulated
        typer.echo(("In simulation: " if in_simulation else "") + words.ending(ended, told=told))
        if not ended.invalid:
            say(f"It took {ended.seconds:.1f} seconds.")
        if after:
            say(after)
        if not ended.invalid:
            say(f"See it again with `{APP_NAME} replay {ended.id}`.")
    raise typer.Exit(words.STOPPED if stop.is_set() else words.exit_code(ended.result))


def test(
    name: str,
    folder: Path,
    skill: Skill,
    params: Params,
    *,
    arm: Arm = None,
    sim: Sim = False,
    trials: Annotated[
        int | None,
        typer.Option(min=1, help="How often to try. 20 if left out, and 100 in a final test."),
    ] = None,
    seed: Seed = None,
    final: Annotated[
        bool,
        typer.Option(
            "--final",
            help="Show how well the finished skill works, in simulated scenes that nobody has seen "
            "before. All final tests are listed, also the bad ones.",
        ),
    ] = False,
    true_positions: Annotated[
        bool,
        typer.Option(
            "--true-positions",
            help="Tell the skill where things are, and don't use the camera. This separates "
            "mistakes in moving from mistakes in seeing, and is no measure of the skill.",
        ),
    ] = False,
    device: Device = None,
    yes: Yes = False,
    json: Json = False,
) -> None:
    say: Callable[[str], None] = _nothing if json else typer.echo
    arm = which(arm)
    robot = _arm(arm)
    config = _config()
    if config and config.arm == arm and not sim:
        if true_positions or final:
            what = "A final test is a simulation" if final else "Only a simulation knows them"
            raise words.stop(f"{what}. Add --sim.", words.WRONG_USAGE)
        mine = real.mine(robot, config)
        # Whoever starts a real arm has to see what happens, whatever the output is for.
        loud = functools.partial(typer.echo, err=say is _nothing)
        level = _refuse_unless_it_fits(skill, folder, mine.robot, loud, real_arm=True)
        fetching.get(folder, skill, yes=yes)
        first = random.randrange(1_000_000) if seed is None else seed  # noqa: S311
        with stoppable(real=True) as stop:
            runs = by_hand.test(
                arm,
                mine,
                folder,
                skill,
                params,
                config,
                level,
                trials or 20,
                first,
                loud,
                stop,
                device,
            )
        recorder.tidy()
        if json:
            typer.echo("[" + ",\n".join(ended.model_dump_json() for ended in runs) + "]")
        say(f"\n{skill.name} on a real {robot.profile.display_name}: {words.count(runs)}")
        say(real.how_to_let_go(robot))
        if stop.is_set():
            raise typer.Exit(words.STOPPED)
        if all(ended.invalid for ended in runs):
            raise typer.Exit(words.exit_code(runs[-1].result) if runs else words.HARDWARE)
        raise typer.Exit(words.WORKED)
    _refuse_unless_it_can_be_simulated(skill)
    _refuse_unless_it_fits(skill, folder, robot, say, real_arm=False)
    fetching.get(folder, skill, yes=yes)
    first = random.randrange(1_000_000) if seed is None else seed  # noqa: S311
    goal = None
    if final:
        if seed is not None or true_positions:
            why = "The seeds of a final test are drawn anew, and its trials use the camera."
            raise words.stop(f"{why} Leave out --seed and --true-positions.", words.WRONG_USAGE)
        trials = trials or approving.FINAL
        goal, first = approving.begin(folder, skill, params, arm, trials)
    elif changed := approving.warn(folder, skill):
        say(f"\n{changed}")
    trials = trials or 20
    began = datetime.now(UTC)
    say(f"\n{trials} simulated trials, each with its own scene. The seeds start at {first}.")
    # Each trial is quick but needs one core, so do several at a time.
    at_once = min(trials, max(1, (os.cpu_count() or 1) // 2))
    if isinstance(skill, LearnedSkill):
        at_once = 1  # each would load the model once more, and nobody has measured the memory yet
    helpers = multiprocessing.get_context("spawn")
    over = helpers.Event()
    with (
        stoppable(_end_helpers) as stop,
        ProcessPoolExecutor(at_once, helpers, _trials_end_with, (over,)) as pool,
    ):
        options = [
            Options(
                seed=first + number,
                true_positions=true_positions,
                test=began,
                final=goal,
                device=device,
            )
            for number in range(trials)
        ]
        with _deaf_to_ctrl_c():  # and so are the helpers, which start here
            waiting = [pool.submit(_trial, arm, name, dict(params), each) for each in options]
        for number, trial in enumerate(waiting, 1):
            while not (stop.is_set() or trial.done()):
                wait([trial], timeout=0.1)
            if stop.is_set():
                over.set()
                pool.shutdown(cancel_futures=True)
                break
            ended = trial.result()
            say(f"  {number:>3}  run {ended.id:<5} {_short(ended)}")
    if stop.is_set():
        for run in list(recorder.newest()):
            if run.test == began and run.result is None:
                recorder.leave_out(run.id, words.STOPPED_EARLY)
    runs = sorted((run for run in recorder.newest() if run.test == began), key=lambda run: run.seed)
    recorder.tidy()
    if json:
        typer.echo("[" + ",\n".join(ended.model_dump_json() for ended in runs) + "]")
    how = "simulated"
    if skill.requires.cameras:
        how += ", true positions" if true_positions else ", seen by camera"
    say(f"\n{skill.name} on {robot.profile.display_name}, {how}: {words.count(runs)}")
    if final:
        say(f"\n{approving.all_of_them(folder, skill, list(recorder.newest()))}\n")
    say(_only_simulated(skill, folder, robot))
    if stop.is_set():
        raise typer.Exit(words.STOPPED)
    raise typer.Exit(words.FAILED if all(ended.invalid for ended in runs) else words.WORKED)


def scene(
    name: str,
    folder: Path,
    skill: Skill,
    params: Params,
    *,
    arm: Arm = None,
    out: Annotated[Path | None, typer.Option(help="Where to write the picture.")] = None,
    approve: Annotated[
        bool,
        typer.Option(
            "--approve", help="Agree to these scenes and to this check, before a final test."
        ),
    ] = False,
) -> None:
    _refuse_unless_it_can_be_simulated(skill)
    out = out or Path(f"{skill.name.replace('/', '-')}-scenes.png")
    approving.show(name, folder, skill, params, _arm(which(arm)), out, approve=approve)


def new_skill(name: str, source: str | None) -> None:
    try:
        folder, skill = starting.new(name, source or str(starting.STARTER))
    except (ValueError, OSError, NotFound, FileError) as error:
        raise words.stop(str(error), words.WRONG_USAGE) from None
    typer.echo(f"Made the folder {folder}. This skill already runs:\n")
    typer.echo(f"  {starting.how_to_run(name, skill)}\n")
    typer.echo("What the robot does is in skill.py, what lies on the table is in scene.py, and how")
    typer.echo(f"to tell whether it worked is in skill.yaml. {GUIDE}")


def demo(arm: str | None, *, headless: bool) -> None:
    arm = which(arm)
    robot = _arm(arm)
    codes = []
    for name in dict.fromkeys(name for name, _, _ in DEMO):
        folder, skill = library.skill(name)
        _refuse_unless_it_fits(skill, folder, robot, _nothing, real_arm=False)
    typer.echo("This is a simulation, so nothing real moves.")
    with stoppable() as stop, live(not headless, typer.echo) as show:
        for name, params, seed in DEMO:
            folder, skill = library.skill(name)
            chosen = " ".join(f'--{key} "{value}"' for key, value in params.items())
            typer.echo(f"\n{APP_NAME} run {name} {chosen}")
            ended = runtime.simulate(
                arm,
                robot,
                folder,
                skill,
                params,
                Options(seed=seed),
                say=lambda text: typer.echo(f"  {text}"),
                show=show,
                stop=stop,
            )
            typer.echo(words.ending(ended, told=True))
            codes.append(words.exit_code(ended.result))
            if stop.is_set():
                raise typer.Exit(words.STOPPED)
    typer.echo("\nNow you, with a new scene every time:")
    sim = " --sim" if _config() else ""  # or a real arm would move
    typer.echo(f'\n  {APP_NAME} run pick-cube --object "green cube"{sim}')
    raise typer.Exit(max(codes))


def list_skills(arm: str | None, *, json: bool) -> None:
    robot = _arm(which(arm))
    names = library.skills()
    width = max(14, *map(len, names))
    entries, broken = [], []
    planner = runtime.planners_for(robot)
    if not json:
        typer.echo(f"On {robot.profile.display_name}:")
    for name in names:
        try:
            folder, skill = library.skill(name)
        except (NotFound, FileError) as error:
            broken.append(str(error))
            continue
        checks, known = _compare(robot, skill, planner), real.trials(skill, folder, robot)
        if json:
            entries.append({"name": skill.name, "version": skill.version, **_fit(checks, known)})
        else:  # at once, because comparing all of them can take half a minute
            start = f"  {skill.name:<{width}} {matcher.level(checks, known):<15} "
            ours = not library.is_shared(name)
            typer.echo(
                start + skill.description if ours else words.theirs(start, skill.description)
            )
    if json:
        typer.echo(_json(entries))
    for why in broken:
        typer.echo(why if json else f"\n{why}", err=json)


def check(name: str, arm: str | None, *, json: bool) -> None:
    arm = which(arm)
    robot = _arm(arm)
    folder, skill = _skill(name)
    checks = _compare(robot, skill)
    known = real.trials(skill, folder, robot)
    level = matcher.level(checks, known)
    if json:
        typer.echo(_json({"skill": skill.name, "arm": arm, **_fit(checks, known)}))
    else:
        typer.echo(words.headline(skill.name, robot.profile.display_name, level))
        typer.echo(words.table(checks))
        if level is not Level.NOT_COMPATIBLE:
            typer.echo(real.known(skill, folder, robot))
        if skill.setup and level is not Level.NOT_COMPATIBLE:
            typer.echo(f"Before you run it on a real arm: {skill.setup.text}")
    raise typer.Exit(words.NOT_COMPATIBLE if level is Level.NOT_COMPATIBLE else words.WORKED)


def logs(number: int | None, count: int, invalid: str | None, *, json: bool) -> None:
    if number is None:
        if invalid:
            raise words.stop("Say which run doesn't count.", words.WRONG_USAGE)
        _list_runs(count, json=json)
        return
    if invalid:
        with _readable():
            recorder.leave_out(number, invalid)
    with _readable():
        ended = recorder.load(number)
    typer.echo(ended.model_dump_json(indent=1) if json else explain(ended))


def replay(number: int, *, headless: bool, picture: Path | None, clip: Path | None) -> None:
    with _readable():
        ended = recorder.load(number)
        targets = recorder.targets(ended)
    robot = _arm(ended.arm)
    if robot.profile.profile_version != ended.profile_version:
        raise words.stop(
            f"Run {number} used version {ended.profile_version} of this arm's profile, and it is "
            f"now {robot.profile.profile_version}. The movement might not fit any more.",
            words.WRONG_USAGE,
        )
    typer.echo(f"Run {number}: {ended.skill} on {ended.arm_name}, in simulation.")

    with stoppable() as stop, live(not headless, typer.echo) as watch:

        @contextlib.contextmanager
        def show(simulation: Simulation) -> Iterator[None]:
            with watch(simulation), _filmed(simulation, clip, stop):
                yield
            if picture and not stop.is_set():
                picture.write_bytes(pictures.png(simulation.picture()))

        try:
            runtime.replay(ended, robot, targets, show=show, stop=stop)
        except OSError as error:
            raise words.stop(f"The picture can't be written. {error}", words.WRONG_USAGE) from None
    if stop.is_set():
        raise words.stop("You stopped it.", words.STOPPED)
    typer.echo(words.ending(ended, command="replay"))
    for file in filter(None, (picture, clip)):
        typer.echo(f"Wrote {file}.")


def doctor(*, json: bool) -> None:
    checks = []
    for each in ropaca_doctor.examine(functools.partial(real.settle, ask=not json)):
        checks.append(each)
        if not json:
            typer.echo(words.table([each]))
    if json:
        typer.echo(_json([{"name": c.name, "ok": c.ok, "text": c.text} for c in checks]))
    raise typer.Exit(words.WORKED if all(each.ok for each in checks) else words.HARDWARE)


def setup(arm: str | None, *, port: str | None) -> None:
    _refuse_on_windows()
    if sys.stdin.isatty():
        _set_aside(own.config_file(), own.config)
        _set_aside(own.calibration_file(), own.calibration)
    config = _config()
    if arm is None and (config is None or _is_gone(config.arm)):
        _needs_a_keyboard()
        typer.echo(WHICH_ARM)
        arm = {"1": USUAL, "2": HOMEMADE, "3": IN_ROS}[wizard.choose("Which one?", ["1", "2", "3"])]
    name = which(arm)
    if name == HOMEMADE:
        _setup_homemade(None, None, port)
        return
    if name == IN_ROS or _arm(name).profile.controller.backend == "ros2":
        from ropaca.cli import ros_setup

        _needs_a_keyboard()
        with _hardware_problems("Nothing was saved."):
            ros_setup.setup()
        return
    robot = _arm(name)
    _needs_a_keyboard()
    if robot.profile.controller.backend == "firmware":
        if not template.is_like_ours(robot):
            raise words.stop(
                f"{APP_NAME} can only simulate {robot.profile.display_name}. Its joints aren't "
                f"like those of the arms that it can measure. {ADD_YOUR_ARM}",
                words.NOT_COMPATIBLE,
            )
        _setup_homemade(name, robot, port)
        return
    if robot.profile.controller.backend != "serial_bus":
        raise words.stop(
            f"{APP_NAME} can only simulate {robot.profile.display_name} so far. {ROADMAP}",
            words.NOT_COMPATIBLE,
        )
    with _hardware_problems("Nothing was saved."):
        wizard.setup(name, robot, port)


def _set_aside(file: Path, read: Callable[[], object]) -> None:
    """A file that nobody can read any more must not keep anyone from making a new one."""
    try:
        read()
    except FileError as error:
        old = file.with_suffix(".old")
        file.replace(old)
        typer.echo(f"{error}\nSo its name is {old.name} now, and this makes a new one.")


def _setup_homemade(name: str | None, given: Robot | None, port: str | None) -> None:
    from ropaca.cli import homemade

    _needs_a_keyboard()
    with _with_servos_on(f"{homemade.HOLDS} {homemade.KEPT}") as stop:
        homemade.setup(name, given, port, stop)


def validate_profile(arm: str) -> None:
    robot = _arm(library.arm_name(arm))
    typer.echo(f"{robot.file} has no mistakes.")
    if robot.profile.controller.backend == "firmware":
        can = "can" if template.is_like_ours(robot) else "can't"
        typer.echo(f"`{APP_NAME} setup` {can} measure such an arm. {ADD_YOUR_ARM}")


def export_profile(arm: str | None, author: str | None) -> None:
    if arm is None and _config() is None:  # or this would copy ours, with someone else's name on it
        raise words.stop(
            f"No arm is set up on this computer. `{APP_NAME} setup` does that, or --arm says which "
            "one to copy.",
            words.WRONG_USAGE,
        )
    robot = _arm(which(arm))
    to = Path(robot.profile.model)
    files = _copy(robot, to, author)
    profile = Robot.load(to / robot.file.name).profile
    typer.echo(
        f"Made the folder {to}: {', '.join(files)}\n\n"
        "It describes this type of arm: its lengths, its servos, and how far each joint may turn. "
        "It says nothing about your computer, and the zero points of your servos aren't in it.\n\n"
        f"Its author is given as: {profile.author}\n"
        f"Its license, which says what others may do with it: {profile.license}\n"
        f"To change these, edit {to / robot.file.name}.\n\n"
        "Whoever gets the folder and has built the same arm needs two commands:\n\n"
        f"  {APP_NAME} profile import ./{to}\n"
        f"  {APP_NAME} setup --arm {to}"
    )


def import_profile(folder: str) -> None:
    if "/" not in folder and "\\" not in folder:
        folder = f"./{folder}"
    robot = _arm(library.arm_name(folder))
    name = robot.profile.model
    if name in library.arms():
        raise words.stop(
            f"There is an arm called {name} already. To have both, change `model` in {robot.file}.",
            words.WRONG_USAGE,
        )
    _copy(robot, library.own_arms() / name)
    fastest = max(joint.max_speed_dps for joint in robot.profile.joints)
    typer.echo(
        f"Added {robot.profile.display_name}, by {robot.profile.author}. "
        f"Nobody has tested it on this computer.\n"
        f"Its author lets a joint turn by up to {fastest:g} degrees a second, and the hand move by "
        f"up to\n{robot.profile.limits.max_tool_speed_mps:g} m a second. Arms that `{APP_NAME} "
        f"setup` draws get {template.SPEED_DPS} degrees and {template.TOOL_SPEED:g} m.\n\n"
        f"  {APP_NAME} control --sim --arm {name}   moves a simulated one\n"
        f"  {APP_NAME} setup --arm {name}           sets up a real one"
    )


def _copy(robot: Robot, to: Path, author: str | None = None) -> list[str]:
    try:
        return sharing.copy(robot, to, author)
    except FileExistsError:
        problem = f"There is something called {to} already."
    except (OSError, ValueError, FileError) as error:
        problem = str(error)
    raise words.stop(problem, words.WRONG_USAGE)


def flash(port: str | None, *, yes: bool) -> None:
    from ropaca.cli import flashing

    _refuse_on_windows()
    if not yes:
        _needs_a_keyboard()
    flashing.flash(port, yes=yes)


def calibrate(role: str, *, sheet: Paper | None) -> None:
    from ropaca.cli import calibrating, homemade

    if sheet:
        with _hardware_problems("There is no sheet now."):
            calibrating.print_sheet(sheet)
        return
    _refuse_on_windows()
    config = _config()
    try:
        before = own.calibration()
    except FileError as error:
        raise words.stop(str(error), words.WRONG_USAGE) from None
    if config is None or before is None:
        raise words.stop(f"First comes the arm itself: `{APP_NAME} setup`.", words.HARDWARE)
    robot = _arm(config.arm)
    roles = [camera.role for camera in robot.profile.cameras]
    if role not in roles:
        known = f"Those it can have: {', '.join(roles)}." if roles else "It has none."
        raise words.stop(f"This arm has no camera called {role}. {known}", words.WRONG_USAGE)
    _needs_a_keyboard()
    after = "Nothing was saved."
    if robot.profile.controller.guesses or real.is_in_ros(robot):
        holds = real.HOLDS if real.is_in_ros(robot) else homemade.HOLDS
        with _with_servos_on(f"{after} {holds}") as stop:
            calibrating.calibrate(role, robot, config, before, stop, open_browser=True)
        return
    with _hardware_problems(after):
        calibrating.calibrate(role, robot, config, before, threading.Event(), open_browser=True)


def _refuse_on_windows() -> None:
    """Everything that can move a real arm comes through here first."""
    if sys.platform == "win32":
        raise words.stop(
            "Real arms need Linux or a Mac. On Windows, nobody has tried to stop one with the "
            f"keyboard, not even a fake one. `{APP_NAME} run wave --sim` moves a simulated one.",
            words.NOT_COMPATIBLE,
        )


def _needs_a_keyboard() -> None:
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        raise words.stop("This needs a keyboard. Run it in a terminal.", words.WRONG_USAGE)


@contextlib.contextmanager
def _with_servos_on(after: str) -> Iterator[threading.Event]:
    """Someone moves the arm with the keys, and it can stop for many reasons."""
    with _hardware_problems(after), stoppable(real=True) as stop:
        try:
            yield stop
        except (Refused, SafetyStop) as error:
            ended = words.exit_code(Result(success=False, code=error.code))
            code = words.STOPPED if stop.is_set() else ended
            raise words.stop(f"\n{error} {after}", code) from None


@contextlib.contextmanager
def _hardware_problems(after: str) -> Iterator[None]:
    try:
        yield
    except (OSError, ValueError, ImportError, FileError) as error:
        raise words.stop(f"{error} {after}", words.HARDWARE) from None
    except KeyboardInterrupt:
        raise words.stop(f"\n{after}", words.STOPPED) from None


def control(arm: str | None, *, sim: bool, headless: bool) -> None:
    arm = which(arm)
    robot, config = _arm(arm), _config()
    if sim or not config or config.arm != arm:
        config = None
    _needs_a_keyboard()
    with stoppable(real=bool(config)) as stop, live(not (headless or config), typer.echo) as show:
        steering.control(robot, config, stop, show)
    typer.echo("")
    if config:
        typer.echo(real.how_to_let_go(robot))


def record(
    arm: str | None,
    task: str,
    out: Path,
    leader: str | None,
    episodes: int,
    seconds: float,
    rate: int,
    speed: float,
    *,
    sim: bool,
    headless: bool,
    yes: bool,
) -> None:
    from ropaca.cli import teaching

    arm = which(arm)
    robot, config = _arm(arm), _config()
    if not sim and (config is None or config.arm != arm):
        raise words.stop(
            f"No real {robot.profile.display_name} is set up on this computer. Run `{APP_NAME} "
            "setup`, or add --sim to practise with a simulated one.",
            words.HARDWARE,
        )
    _needs_a_keyboard()
    how = teaching.How(task, out, leader, episodes, seconds, rate, speed, headless)
    raise typer.Exit(teaching.record(arm, robot, None if sim else config, how, yes=yes))


def finetune(
    name: str,
    data: Path,
    out: Path | None,
    steps: int | None,
    device: str | None,
    arm: str | None,
    *,
    cloud: bool,
    yes: bool,
) -> None:
    from ropaca.cli import teaching

    folder, skill = _skill(name)
    if not isinstance(skill, LearnedSkill):
        raise words.stop(
            f"{skill.name} is a program and not a neural network, so there is nothing to train.",
            words.WRONG_USAGE,
        )
    if skill.action.space != "joint":
        raise words.stop(
            f"{skill.name} knows no joints, but only where the hand is. {APP_NAME} can't train "
            "such a network yet, because it records and trains with joint angles.",
            words.NOT_COMPATIBLE,
        )
    robot = _arm(which(arm))
    plan = teaching.plan(folder, skill, robot, data, out, steps, device, yes=yes)
    _refuse_unless_it_fits(plan.skill, folder, robot, _nothing, real_arm=False)
    if cloud:
        typer.echo(teaching.in_the_cloud(plan))
        return
    raise typer.Exit(teaching.train(plan, yes=yes))


def ros(arm: str | None, *, sim: bool, headless: bool, allow_moves: bool, speed: float) -> None:
    from ropaca.cli import offering

    arm = which(arm)
    robot, config = _arm(arm), _config()
    if sim or not config or config.arm != arm:
        config = None
    with (
        stoppable(real=bool(config)) as stop,
        live(not (headless or config), typer.echo) as show,
    ):
        try:
            offering.offer(arm, robot, config, stop, show, moves=allow_moves, speed=speed)
        except (Refused, SafetyStop) as error:
            typer.echo(str(error), err=True)
            ended = Result(success=False, code=error.code)
            raise typer.Exit(words.STOPPED if stop.is_set() else words.exit_code(ended)) from None
        except (OSError, ValueError) as error:
            raise words.stop(str(error), words.HARDWARE) from None
    if config and allow_moves:
        typer.echo(real.how_to_let_go(robot))


def stop(*, release: bool, yes: bool) -> None:
    config = _config()
    robot = _arm(config.arm) if config else None
    real.stop(release=release, yes=yes, config=config, robot=robot)


def settings(*, json: bool) -> None:
    config = _config()
    chosen = os.environ.get(ARM_VARIABLE)
    home = f"{APP_NAME.upper()}_HOME"
    here, default = str(own.config_file()), "the default"
    found = [
        ("files", str(folders.data()), home if home in os.environ else default),
        ("arm", which(chosen), ARM_VARIABLE if chosen else here if config else default),
    ]
    if registry.VARIABLE in os.environ:
        found.append(("list of skills", registry.address(), registry.VARIABLE))
    if config:
        found.append(("port", config.port, here))
        found += [(f"{role} camera", str(it), here) for role, it in config.cameras.items()]
    if json:
        typer.echo(_json([{"name": n, "value": v, "from": where} for n, v, where in found]))
        return
    for name, value, where in found:
        typer.echo(f"  {name:<14} {value}  (from {where})")


# --- Parts that several commands need ---


def _nothing(text: str) -> None:
    pass


def _json(data: object) -> str:
    import json

    return json.dumps(data, indent=1)


def _config() -> own.Config | None:
    try:
        return own.config()
    except FileError as error:
        what = f"`{APP_NAME} setup` makes a new one. If you have no real arm, delete this file."
        raise words.stop(f"{error}\n{what}", words.WRONG_USAGE) from None


def which(arm: str | None) -> str:
    """The arm that was asked for, or that is set up, or else the usual one."""
    if arm:
        return library.arm_name(arm)
    config = _config()
    return config.arm if config else USUAL


def _is_gone(name: str) -> bool:
    try:
        library.arm(name)
    except NotFound:
        return True
    except FileError:  # it is there, and whoever reads it next explains what is wrong
        return False
    return False


def _arm(name: str) -> Robot:
    try:
        return library.arm(name)
    except (NotFound, FileError) as error:
        why, config = str(error), _config()
        if config and config.arm == name:  # nobody has typed that name
            why += (
                f"\nIt is the one that is set up here, in {own.config_file()}. `{APP_NAME} setup` "
                f"sets up another one, and --arm {USUAL} takes a simulated one."
            )
        raise words.stop(why, words.WRONG_USAGE) from None


def _compare(
    robot: Robot, skill: Skill, planner: Callable[[Skill | None], Planner] | None = None
) -> list[matcher.Check]:
    try:
        return matcher.compare(skill, (planner or runtime.planners_for(robot))(skill))
    except FileError as error:  # some mistakes in a profile only show once the arm is built
        raise words.stop(str(error), words.WRONG_USAGE) from None


def _skill(name: str) -> tuple[Path, Skill]:
    try:
        return library.skill(name)
    except (NotFound, FileError) as error:
        raise words.not_there(error) from None


@contextlib.contextmanager
def _readable() -> Iterator[None]:
    try:
        yield
    except Unreadable as error:
        raise words.stop(str(error), words.WRONG_USAGE) from None


def _fit(checks: list[matcher.Check], known: Trials) -> dict[str, Any]:
    return {
        "level": matcher.level(checks, known),
        "real_trials": {"worked": known.successes, "of": known.total},
        "checks": [{"name": c.name, "ok": c.ok, "text": c.text} for c in checks],
    }


def _refuse_unless_it_can_be_simulated(skill: Skill) -> None:
    if not skill.simulation.supported:
        raise words.stop(
            f"{skill.name} can't be simulated. It needs a real arm.", words.NOT_COMPATIBLE
        )


def _refuse_unless_it_fits(
    skill: Skill, folder: Path, robot: Robot, say: Callable[[str], None], *, real_arm: bool
) -> Level:
    checks = _compare(robot, skill)
    level = matcher.level(checks, real.trials(skill, folder, robot))
    summary = words.headline(skill.name, robot.profile.display_name, level)
    summary += "\n" + words.table(checks)
    if level is Level.NOT_COMPATIBLE:
        raise words.stop(summary, words.NOT_COMPATIBLE)
    say(summary)
    simulated = real.simulated_trials(skill, folder, robot) if real_arm else Trials(0, 0)
    if real_arm and not matcher.may_move_a_real(robot.profile.model, skill, simulated):
        raise words.stop(
            f"\n{skill.name} never learned on this kind of arm, and nobody can foresee what a "
            "neural network does there. Before it\nmoves a real one, it has to work in at least "
            f"half of {matcher.ENOUGH} simulated trials. So far, that is {simulated}.\n\n"
            f"  {APP_NAME} test {skill.name} --sim",
            words.NOT_COMPATIBLE,
        )
    return level


def _only_simulated(skill: Skill, folder: Path, robot: Robot) -> str:
    """Simulated runs say little about real ones, so say how much is known about those."""
    waits = f"{real.SIMULATION_WAITS}\n" if isinstance(skill, LearnedSkill) else ""
    return waits + real.known(skill, folder, robot)


@contextlib.contextmanager
def live(wanted: bool, say: Callable[[str], None]) -> Iterator[Show]:
    """The live view, unless nobody is there to see it."""
    if not (wanted and sys.stdout.isatty()):
        yield contextlib.nullcontext
        return
    from ropaca.sim.viewer import LiveView

    with (
        _mujocos_log_apart(),
        LiveView(lambda address: say(f"Watch it at {address} until it ends.")) as view,
    ):
        yield view.watch


@contextlib.contextmanager
def _filmed(simulation: Simulation, out: Path | None, stop: threading.Event) -> Iterator[None]:
    """Film what the simulation does meanwhile."""
    if out is None:
        yield
        return
    out.touch()  # to find out now if that can't be written
    frames: list[NDArray[np.uint8]] = []
    ticks, watched = itertools.count(), simulation.after_tick

    def look() -> None:
        watched()
        if next(ticks) % round(1 / TICK / FRAMES) == 0:
            # Without the last two bits, which nobody sees, the file is a third smaller.
            frames.append(simulation.picture(480, 360) & np.uint8(0xFC))

    simulation.after_tick = look
    yield
    if not stop.is_set():
        out.write_bytes(pictures.clip(frames, FRAMES))


@contextlib.contextmanager
def _mujocos_log_apart() -> Iterator[None]:
    """MuJoCo's page prints its log between our own lines, and has no setting for that.

    What its C++ code prints goes to a file, and what Python prints still goes to the terminal.
    """
    log = folders.data() / "live-view.log"
    log.parent.mkdir(parents=True, exist_ok=True)
    sys.stdout.flush()
    before, python = os.dup(1), sys.stdout
    try:
        with log.open("wb") as file:
            os.dup2(file.fileno(), 1)
        with os.fdopen(os.dup(before), "w", buffering=1) as sys.stdout:
            yield
    finally:
        os.dup2(before, 1)
        if sys.platform == "win32":
            # `dup2` closes what typer remembers as the terminal there, and its next word would end
            # the program. It writes to any other stream as it is, so leave it a copy.
            sys.stdout = os.fdopen(before, "w", buffering=1, encoding="utf-8")
        else:
            os.close(before)
            sys.stdout = python


def _interrupt() -> None:
    raise KeyboardInterrupt


@contextlib.contextmanager
def stoppable(
    end: Callable[[], None] = _interrupt, *, real: bool = False
) -> Iterator[threading.Event]:
    """Ctrl+C, `kill` and closing the terminal stop the arm. With a real one, so does Ctrl+Z.

    If that hasn't worked after two seconds, doing it again ends the program. Before that it does
    nothing, because it would interrupt the stopping, and a key that is held down repeats itself.
    """
    if real:
        _refuse_on_windows()
    stop, last = threading.Event(), -math.inf

    def ask(number: int, frame: object) -> None:
        nonlocal last
        if time.monotonic() < last + AGAIN:
            return
        again, last = last > -math.inf, time.monotonic()
        if again:  # what else has set `stop`, such as the space bar, has just begun to work
            end()
        stop.set()
        if keys.asking.is_set():
            _interrupt()

    wanted = ["SIGINT", "SIGTERM", "SIGHUP", "SIGQUIT"]  # Windows doesn't have the last two
    if real:  # it would put the program to sleep, and the arm would be left to itself
        wanted.append("SIGTSTP")
    signals = [getattr(signal, name) for name in wanted if hasattr(signal, name)]
    before = [signal.signal(each, ask) for each in signals]
    keys.stopped, nobody = stop.is_set, keys.stopped
    try:
        yield stop
    finally:
        keys.stopped = nobody
        if stop.is_set():  # only the last words are left, and the key may still be held down
            before[0] = signal.SIG_IGN  # Ctrl+C
        for each, handler in zip(signals, before, strict=True):
            signal.signal(each, handler)


@contextlib.contextmanager
def _deaf_to_ctrl_c() -> Iterator[None]:
    """For starting helpers. A terminal sends Ctrl+C to all of them, and it would kill one that is
    still loading or between two trials. The main process tells them instead."""
    before = signal.signal(signal.SIGINT, signal.SIG_IGN)
    try:
        yield
    finally:
        signal.signal(signal.SIGINT, before)


def _end_helpers() -> None:
    """An exception would interrupt the pool while it waits for its thread. Python 3.12 then takes
    that thread for finished, nobody tells the helpers to end, and the program waits for ever.
    """
    for helper in multiprocessing.active_children():
        helper.kill()


_over: Event  # only helpers have it. It is set when the test ends early


def _trials_end_with(over: Event) -> None:
    global _over
    _over = over
    signal.signal(signal.SIGINT, signal.SIG_IGN)  # as `_deaf_to_ctrl_c`, which Windows forgets


_cached_arm = functools.cache(library.arm)


def _trial(arm: str, name: str, params: Params, options: Options) -> Run:
    """Runs in a helper process."""
    if _over.is_set():  # a few are handed out before anyone has time for them
        raise CancelledError
    folder, skill = library.skill(name)
    ended = runtime.simulate(arm, _cached_arm(arm), folder, skill, params, options, stop=_over)
    if ended.result and ended.result.code == "stopped_by_user":
        recorder.leave_out(ended.id, words.STOPPED_EARLY)
    return ended


def _short(ended: Run) -> str:
    result = ended.result
    if result is None:
        return "never ended"
    if ended.invalid:
        return f"left out: {ended.invalid}"
    return f"{words.verdict(result)} {result.message}"


def _list_runs(count: int, *, json: bool) -> None:
    # A test is one line, however many trials it had.
    groups = itertools.groupby(recorder.newest(), key=lambda each: each.test or each.id)
    entries = [list(group) for _, group in itertools.islice(groups, count)]
    if json:
        found = itertools.chain.from_iterable(entries)
        typer.echo("[" + ",\n".join(each.model_dump_json() for each in found) + "]")
        return
    if not entries:
        typer.echo(f"Nothing has been run yet. Try `{APP_NAME} demo`.")
    for runs in reversed(entries):
        last, first = runs[0], runs[-1]
        when = first.started.astimezone().strftime("%d %b %H:%M")
        what = f"{first.skill} on {_on_what(first)}"
        if first.test:
            what += " (final test)" if first.final else ""
            typer.echo(f"{first.id}-{last.id}  {when}  {what}: {words.count(runs)}")
        else:
            typer.echo(f"{first.id}  {when}  {what}: {_short(first)}")


def _on_what(run: Run) -> str:
    if not run.simulated:
        return f"a real {run.arm_name}" + (", positions estimated" if run.estimated else "")
    return f"{run.arm_name}, simulated" + (", true positions" if run.true_positions else "")


def explain(ended: Run) -> str:
    when = ended.started.astimezone().strftime("%d %B %Y at %H:%M")
    options = ", ".join(f"{key} {value}" for key, value in ended.params.items())
    lines = [
        f"Run {ended.id}: {ended.skill} {ended.skill_version} on {_on_what(ended)}, {when}",
        f"With {options or 'no options'}"
        + (f" and seed {ended.seed}." if ended.simulated else "."),
        "",
        *(f"{event.time:6.1f} s  {event.text}" for event in ended.events),
        *([""] if ended.events else []),
        words.ending(ended, command="logs"),
    ]
    if ended.invalid:
        lines.append(f"This run doesn't count: {ended.invalid}")
    return "\n".join(lines)
