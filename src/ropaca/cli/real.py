"""Commands that move a real arm. Nothing here starts by itself: a person has to say so."""

import contextlib
import sys
import threading
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path

import typer

from ropaca import APP_NAME, cameras, library, own, recorder
from ropaca.cli import keys, words
from ropaca.firmware.link import Link
from ropaca.firmware.messages import LET_GO as LET
from ropaca.firmware.messages import Kind
from ropaca.matcher import Level, Trials
from ropaca.protocol import SceneObject
from ropaca.recorder import Run
from ropaca.robot import Robot
from ropaca.runtime import remote
from ropaca.runtime import run as runtime
from ropaca.runtime.run import Options, Params
from ropaca.safety import SafetyLayer
from ropaca.schemas import FileError, Skill
from ropaca.serial_bus.fitting import Fitting
from ropaca.types import Backend, Camera

# The most that a skill gets of the arm's full speed until it has once run to its end on this arm.
FIRST_SPEED = 0.25

GO = "go"
LIMP = "The arm is limp now. Lower it to the table."
LET_GO = f"If the arm still holds its position, `{APP_NAME} stop --release` lets go of it."
STAY = (
    "Keep your hands and face away from it, and a switch for its power in reach. If it is limp, "
    'hold it up by\nthe upper arm with one hand, and type "go" with the other. Let go once '
    f"{APP_NAME} says that the arm holds itself."
)
# Nobody should hold an arm that may jump, so something soft has to do it.
STAY_AWAY = (
    "Its servos can't say where they are. So put the arm into its home pose now, as exactly as you "
    f"can:\n`{APP_NAME} control --sim` shows it. The servos switch on one after another, and each "
    "one jumps to where\nit should be. If the arm doesn't stay up by itself, lean it on something "
    "soft, such as a rolled towel. Keep\nyour hands and face away from it, and a switch for its "
    "power in reach."
)


@dataclass(frozen=True)
class Mine:
    """The arm that is set up on this computer."""

    robot: Robot  # with its own limits
    backend: Backend
    calibration: str  # a fingerprint
    cameras: Mapping[str, own.CameraPlace]


def mine(robot: Robot, config: own.Config) -> Mine:
    try:
        calibration = own.calibration()
        if calibration is None:
            raise words.stop(
                f"This arm isn't calibrated yet, so nothing may move it. Run `{APP_NAME} setup`.",
                words.HARDWARE,
            )
        robot, backend = calibration.backend(robot, config.port)
    except FileError as error:
        raise words.stop(str(error), words.WRONG_USAGE) from None
    text = calibration.model_dump_json().encode()
    fingerprint = sha256(text).hexdigest()[:12]
    return Mine(robot, backend, fingerprint, calibration.cameras)


def run(
    arm: str,
    mine: Mine,
    folder: Path,
    skill: Skill,
    params: Params,
    config: own.Config,
    level: Level,
    say: Callable[[str], None],
    stop: threading.Event,
) -> Run:
    """Say what is about to happen, ask, and do it."""
    with looking(skill, config, mine) as eyes:
        speed = speed_for(skill, folder, mine)
        say(about_to(skill, mine.robot, config, speed, level))
        if level is Level.VERIFIED and speed == 1:
            need_a_person()
        else:
            ask_to_begin()
        say("")
        options = Options(speed=speed, calibration=mine.calibration)
        return perform(arm, mine, folder, skill, params, options, eyes, say, stop, limp=True)


def perform(
    arm: str,
    mine: Mine,
    folder: Path,
    skill: Skill,
    params: Params,
    options: Options,
    eyes: Mapping[str, Camera],
    say: Callable[[str], None],
    stop: threading.Event,
    objects: tuple[SceneObject, ...] = (),
    *,
    limp: bool,
) -> Run:
    with keys.pressed(lambda key: stop.set() if key == " " else None):
        ended = runtime.perform(
            arm,
            mine.robot,
            folder,
            skill,
            params,
            options,
            mine.backend,
            eyes,
            objects=objects,
            limp=limp,
            say=lambda text: say(f"  {text}"),
            stop=stop,
            reachable=lambda safety: reachable(skill.name, safety, stop),
        )
    if ended.result and ended.result.success is None:
        ended = _ask_how_it_went(ended)
    return ended


def speed_for(skill: Skill, folder: Path, mine: Mine) -> float:
    """Slow, until exactly this skill has worked once on exactly this arm, set up like now."""
    now = library.fingerprint(folder)
    worked = any(
        run.skill_hash == now
        and run.calibration == mine.calibration
        and _same_kind(run, mine.robot)
        and not (run.simulated or run.invalid)
        and run.result is not None
        and run.result.success is True
        for run in recorder.newest()
    )
    return 1.0 if worked else FIRST_SPEED


def ask_to_begin() -> None:
    """Only a person at a terminal can answer this. No option, setting or pipe does it for them."""
    need_a_person()
    try:
        said = keys.ask(f'Type "{GO}" and press Enter to begin:').strip().lower()
    except KeyboardInterrupt:
        said = ""
    if said != GO:
        raise words.stop("Nothing has moved.", words.STOPPED)


def need_a_person() -> None:
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        raise words.stop(
            "The arm would move now, and a person has to agree to that. Run this command yourself, "
            "in a terminal, and stay beside the arm.",
            words.SAFETY,
        )


def stop(*, release: bool, yes: bool, config: own.Config | None, robot: Robot | None) -> None:
    """The arm stops first, before any question."""
    at_once = release and (yes or not sys.stdin.isatty())
    what = _order("release" if at_once else "stop")
    if what:
        typer.echo(f"Stopped {what}. {LIMP if at_once else 'The arm stands still.'}")
    elif not (release and config and robot):
        typer.echo(f"Nothing that {APP_NAME} started is moving an arm.")
        if config:
            typer.echo(LET_GO)
    if not (release and config and robot) or (what and at_once):
        return
    if not at_once:
        typer.echo("The arm goes limp now, and drops what it holds. Hold it by the upper arm.")
        keys.ask("Press Enter to let go of it.")
    if at_once or not _order("release"):  # the program that moved it may have ended by now
        # This has to work with a servo that is too hot, and with a wrong calibration. So it asks
        # nothing, and only switches the motors off.
        try:
            _let_go(robot, config.port)
        except (OSError, ValueError) as error:
            why = f"{error} Hold the arm, and switch off its power."
            raise words.stop(why, words.HARDWARE) from None
    typer.echo(LIMP)


def _let_go(robot: Robot, port: str) -> None:
    if robot.profile.controller.guesses:
        with contextlib.closing(Link(port)) as board:
            board.meet()
            board.ask(Kind.STOP, LET)
        return
    with contextlib.closing(Fitting(robot, port)) as servos:
        servos.let_go()


def stay(robot: Robot) -> str:
    """What to do while the motors are switched on."""
    return STAY_AWAY if robot.profile.controller.guesses else STAY


def _order(what: remote.Order) -> str | None:
    try:
        return remote.order(what)
    except remote.NoReaction:
        raise words.stop(
            "The arm hasn't confirmed the stop. Switch off its power now.", words.HARDWARE
        ) from None


def trials(skill: Skill, robot: Robot) -> Trials:
    """How often this version of the skill worked in real tests on this kind of arm."""
    runs = [run for run in _here(skill, robot) if run.test]
    return Trials(sum(bool(run.result and run.result.success) for run in runs), len(runs))


def known(skill: Skill, robot: Robot) -> str:
    """What real arms have shown so far about this version of the skill."""
    name, tested, runs = robot.profile.display_name, trials(skill, robot), _here(skill, robot)
    if tested.total:
        return f"On a real {name}, it worked in {tested} trials."
    worked = sum(bool(run.result and run.result.success) for run in runs)
    once = f" You have run it here, and it worked {worked} of {len(runs)} times." if runs else ""
    return f"Nobody has tested it on a real {name}.{once}"


def _here(skill: Skill, robot: Robot) -> list[Run]:
    """Its real runs on this kind of arm that count, the oldest first."""
    return [
        run
        for run in reversed(list(recorder.newest()))
        if not (run.simulated or run.invalid)
        and (run.skill, run.skill_version) == (skill.name, skill.version)
        and _same_kind(run, robot)
    ]


def _same_kind(run: Run, robot: Robot) -> bool:
    model, version = robot.profile.model, str(robot.profile.major_version)
    return run.arm_model == model and run.profile_version.split(".")[0] == version


@contextlib.contextmanager
def looking(skill: Skill, config: own.Config, mine: Mine) -> Iterator[Mapping[str, cameras.Webcam]]:
    """The cameras that a skill needs. Call this on the main thread."""
    opened: dict[str, cameras.Webcam] = {}
    try:
        for role in (camera.role for camera in skill.requires.cameras):
            if role not in config.cameras or role not in mine.cameras:
                raise words.stop(
                    f"{skill.name} needs the {role} camera, and it isn't calibrated yet. Run "
                    f"`{APP_NAME} calibrate {role}`.",
                    words.HARDWARE,
                )
            place = mine.cameras[role]
            number = cameras.number_of(place, config.cameras[role])
            opened[role] = cameras.Webcam(number, place)
        yield opened
    except (OSError, ImportError) as error:
        raise words.stop(str(error), words.HARDWARE) from None
    finally:
        for webcam in opened.values():
            webcam.close()


def about_to(skill: Skill, robot: Robot, config: own.Config, speed: float, level: Level) -> str:
    name = robot.profile.display_name
    slow = "" if speed == 1 else ", until this version of the skill has worked once on this arm"
    if speed > min((run.speed for run in _here(skill, robot)[-1:]), default=speed):
        slow = ". That is up to four times as fast as the last time"
    lines = [
        "",
        f"  Skill   {skill.name} {skill.version}: {skill.description}",
        f"  Arm     {name} on {config.port}. This one is real.",
        f"  Speed   at most {speed:.0%} of what the arm may do{slow}",
    ]
    if skill.setup:
        lines.append(f"  First   {skill.setup.text}")
    lines.append("")
    often = "It often fails. " if level is Level.UNRELIABLE else ""
    lines += [
        f"{often}{known(skill, robot)} `{APP_NAME} run {skill.name} --sim` shows it in simulation.",
        f"The arm goes to its home pose, and then the skill begins. {stay(robot)}",
        f"The space bar and Ctrl+C stop it, and so does `{APP_NAME} stop` in another terminal.",
        "",
    ]
    return "\n".join(lines)


@contextlib.contextmanager
def reachable(what: str, safety: SafetyLayer, stop: threading.Event) -> Iterator[None]:
    def obey(order: remote.Order) -> bool:
        stop.set()  # first, or the control loop would move the arm again
        safety.stop("release" if order == "release" else None)
        return safety.stopped

    with remote.reachable(what, obey):
        yield


def _ask_how_it_went(ended: Run) -> Run:
    if not sys.stdin.isatty():
        return ended
    if ended.result:
        typer.echo(ended.result.message, err=True)
    answer = ""
    while answer not in ("y", "n"):
        answer = keys.ask("Did it work? [y/n]").strip().lower()[:1]
    return recorder.judge(ended.id, answer == "y")
