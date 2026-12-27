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
from ropaca.matcher import Level, Trials
from ropaca.protocol import SceneObject
from ropaca.recorder import Run
from ropaca.robot import Robot
from ropaca.runtime import remote
from ropaca.runtime import run as runtime
from ropaca.runtime.run import Options, Params
from ropaca.safety import SafetyLayer, SafetyStop
from ropaca.schemas import FileError, Skill
from ropaca.serial_bus import SerialBus
from ropaca.types import Camera

# The most that a skill gets of the arm's full speed until it has once run to its end on this arm.
FIRST_SPEED = 0.25

GO = "go"
LET_GO = f"If the arm still holds its position, `{APP_NAME} stop --release` lets go of it."
STAY = "Keep your hands away from it, and a switch for its power in reach."


@dataclass(frozen=True)
class Mine:
    """The arm that is set up on this computer."""

    robot: Robot  # with its own limits
    backend: SerialBus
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
        robot, encoders = calibration.fit(robot)
    except FileError as error:
        raise words.stop(str(error), words.WRONG_USAGE) from None
    text = calibration.model_dump_json().encode()
    fingerprint = sha256(text).hexdigest()[:12]
    backend = SerialBus(robot, config.port, encoders)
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
        speed = speed_for(skill, folder, mine.robot)
        say(about_to(skill, mine.robot, config, speed, level))
        if level is not Level.VERIFIED or speed < 1:
            ask_to_begin()
        say("")
        options = Options(speed=speed, calibration=mine.calibration)
        return perform(arm, mine, folder, skill, params, options, eyes, say, stop)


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
            say=lambda text: say(f"  {text}"),
            stop=stop,
            reachable=lambda safety: reachable(skill.name, safety, stop),
        )
    if ended.result and ended.result.success is None:
        ended = _ask_how_it_went(ended)
    return ended


def speed_for(skill: Skill, folder: Path, robot: Robot) -> float:
    return 1.0 if _ran_before(skill, folder, robot) else FIRST_SPEED


def ask_to_begin() -> None:
    """Only a person at a terminal can answer this. No option, setting or pipe does it for them."""
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        raise words.stop(
            "The arm would move now, and a person has to agree to that. Run this command yourself, "
            "in a terminal, and stay beside the arm.",
            words.SAFETY,
        )
    try:
        said = keys.ask(f'Type "{GO}" and press Enter to begin:').strip().lower()
    except KeyboardInterrupt:
        said = ""
    if said != GO:
        raise words.stop("Nothing has moved.", words.STOPPED)


def stop(*, release: bool, yes: bool, config: own.Config | None, robot: Robot | None) -> None:
    if release and not yes:
        typer.echo("The arm goes limp and drops what it holds. Hold on to it.")
        if sys.stdin.isatty():
            keys.ask("Press Enter to let go of it.")
    try:
        what = remote.order("release" if release else "stop")
    except remote.NoReaction:
        raise words.stop(
            "The arm hasn't confirmed the stop. Switch off its power now.", words.HARDWARE
        ) from None
    if what:
        done = "The arm has let go." if release else "The arm stands still."
        typer.echo(f"Stopped {what}. {done}")
        return
    if not (release and config and robot):
        typer.echo(f"Nothing that {APP_NAME} started is moving an arm.")
        if config:
            typer.echo(LET_GO)
        return
    arm = mine(robot, config)
    safety = SafetyLayer(arm.backend, arm.robot, on_event=typer.echo)
    try:
        safety.connect()
        safety.stop("release")
    except (SafetyStop, ValueError, OSError) as error:
        raise words.stop(str(error), words.HARDWARE) from None
    finally:
        safety.disconnect()
    if not safety.stopped:
        raise words.stop("Switch off the arm's power.", words.HARDWARE)


def trials(skill: Skill, robot: Robot) -> Trials:
    """How often this version of the skill worked in real tests on this kind of arm."""
    runs = [
        run
        for run in recorder.newest()
        if not (run.simulated or run.invalid)
        and run.test
        and (run.skill, run.skill_version) == (skill.name, skill.version)
        and run.arm_model == robot.profile.model
        and run.profile_version.split(".")[0] == str(robot.profile.major_version)
    ]
    return Trials(sum(bool(run.result and run.result.success) for run in runs), len(runs))


def _ran_before(skill: Skill, folder: Path, robot: Robot) -> bool:
    """Whether exactly this skill has already run to its end on this kind of arm."""
    now = library.fingerprint(folder)
    return any(
        run.skill_hash == now
        and run.arm_model == robot.profile.model
        and not run.simulated
        and not run.invalid
        and run.result is not None
        and run.result.code not in ("collision_risk", "hardware_fault", "stopped_by_user")
        for run in recorder.newest()
    )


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
    slow = "" if speed == 1 else ", because this version of the skill has never run on it"
    lines = [
        "",
        f"  Skill   {skill.name} {skill.version}: {skill.description}",
        f"  Arm     {name} on {config.port}. This one is real.",
        f"  Speed   at most {speed:.0%} of what the arm may do{slow}",
    ]
    if skill.setup:
        lines.append(f"  First   {skill.setup.text}")
    lines.append("")
    if level is Level.UNTESTED:
        lines.append(
            f"Nobody has tested it on a real {name}. `{APP_NAME} run {skill.name} --sim` shows it "
            "in simulation first."
        )
    elif level is Level.UNRELIABLE:
        lines.append(f"It often fails: it worked in {trials(skill, robot)} real trials.")
    lines += [
        f"The arm goes to its home pose, and then the skill begins. {STAY}",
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
