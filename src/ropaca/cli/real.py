"""Commands that move a real arm. Nothing here starts by itself: a person has to say so."""

import contextlib
import functools
import math
import sys
import threading
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass, replace
from hashlib import sha256
from pathlib import Path

import numpy as np
import typer
from numpy.typing import NDArray

from ropaca import APP_NAME, cameras, library, own, recorder
from ropaca.calibration import NotGoodEnough, NotSeen
from ropaca.calibration.camera import Moved, moved
from ropaca.calibration.sheet import see
from ropaca.cli import keys, words
from ropaca.cli.page import Page
from ropaca.cli.wizard import choose
from ropaca.firmware import let_go, servos_of
from ropaca.firmware.link import Link
from ropaca.firmware.messages import Kind, Status
from ropaca.matcher import Level, Trials
from ropaca.perception import standard
from ropaca.protocol import SceneObject
from ropaca.recorder import Run
from ropaca.robot import Robot
from ropaca.ros2 import RosArm
from ropaca.runtime import remote
from ropaca.runtime import run as runtime
from ropaca.runtime.run import Options, Params
from ropaca.safety import SafetyLayer
from ropaca.schemas import FileError, LearnedSkill, Skill
from ropaca.schemas.profile import PwmServo
from ropaca.serial_bus.fitting import Fitting
from ropaca.types import Backend, Camera, View

# The most that a skill gets of the arm's full speed until it has once run to its end on this arm.
FIRST_SPEED = 0.25

GO = "go"
ONLY_SIMULATED = (
    "This model has only ever seen simulated pictures. Expect it to fail on a real arm."
)
SIMULATION_WAITS = (
    "The simulation stands still while the model thinks, and the real world doesn't. So this "
    "result says nothing about that delay."
)
AS_IN_TRAINING = (
    "The browser shows what the {role} camera sees now, mixed half and half with a picture from "
    "the training.\nPut the things on the table where they were then. The arm itself may stand "
    "elsewhere.\nIf the camera has to move, move it. If the printed sheet isn't on the table, "
    f"press Ctrl+C then,\nand run `{APP_NAME} calibrate {{role}}` before you go on."
)
# When the camera and the sheet aren't to each other as they were.
WHICH = """
The {role} camera doesn't see the printed sheet where it was. So one of the two was moved, and a
picture can't show which:

  camera  by {camera}
  sheet   by {sheet}

If it was both, or if you don't know, say "unsure"."""
ONLY_THE_CAMERA = """
It looks as if the {role} camera was moved, by {camera}.
The printed sheet shows its new place, but only if nobody has moved the sheet as well."""
LIMP = "The arm is limp now. Lower it to the table."
LET_GO = f"If the arm still holds its position, `{APP_NAME} stop --release` lets go of it."
# Its board can't notice that, and goes on asking for the old positions.
POWER_IS_BACK = (
    "\nIf you switch its servos' power off, run that before you switch it on again. Or else all of "
    "them jump\nback to where they were, at once."
)
STAY = (
    "Keep your hands and face away from it, and a switch for its power in reach. If it is limp, "
    'hold it up by\nthe upper arm with one hand, and type "go" with the other. Let go once '
    f"{APP_NAME} says that the arm holds itself."
)
SHOWN = f"`{APP_NAME} control --sim` shows it."
# Nobody should hold an arm that may jump, so something soft has to do it.
STAY_AWAY = (
    "Its servos can't say where they are. So put the arm into its home pose now, as exactly as you "
    "can:\n{shown} If it doesn't stay up by itself, lean it on something soft,\nsuch as a rolled "
    "towel. Then switch its servos' power on, and step back. They start one after another,\nand "
    "each one jumps to where it should be. Keep your hands and face away from it, and a switch for "
    "its\npower in reach."
)
IT_STAYS = (
    "It holds itself, so nothing jumps now. Keep your hands and face away from it, and a switch "
    "for its\npower in reach."
)
# An arm in ROS is never limp because of ropaca, and never switched on by it.
IT_IS_ON = (
    "Its motors are on already. Keep your hands and face away from it, and its emergency stop in "
    "reach."
)
HOLDS = "The arm holds its position."
NOT_LIMP = (
    f"{APP_NAME} can't make an arm in ROS limp. Its own controls do that, or its emergency stop."
)
IT_FALLS = (
    "\nWhen you press Enter, all servos are switched off. If they still hold the arm, it falls "
    "down. So push\nsomething soft under it first, from the side and without touching it, and step "
    "back."
)


@dataclass(frozen=True)
class Mine:
    """The arm that is set up on this computer."""

    robot: Robot  # with its own limits
    backend: Backend
    calibration: str  # a fingerprint
    cameras: Mapping[str, own.CameraPlace]
    simulated: bool = False  # not by ropaca, but in ROS
    notes: tuple[str, ...] = ()  # what to know before it moves

    @property
    def what(self) -> str:
        return "ROS only simulates it" if self.simulated else "This one is real"


def mine(robot: Robot, config: own.Config) -> Mine:
    try:
        calibration = own.calibration()
        if calibration is None:
            raise words.stop(
                f"This arm isn't calibrated yet, so nothing may move it. Run `{APP_NAME} setup`, "
                "or add --sim for a simulated one.",
                words.HARDWARE,
            )
        robot, backend = calibration.backend(robot, config.port)
        simulated, notes = _ask_ros(backend) if isinstance(backend, RosArm) else (False, ())
    except FileError as error:
        raise words.stop(str(error), words.WRONG_USAGE) from None
    except (OSError, ValueError) as error:
        raise words.stop(str(error), words.HARDWARE) from None
    return Mine(robot, backend, _fingerprint(calibration), calibration.cameras, simulated, notes)


def _fingerprint(calibration: own.Calibration) -> str:
    return sha256(calibration.model_dump_json().encode()).hexdigest()[:12]


def _ask_ros(arm: RosArm) -> tuple[bool, tuple[str, ...]]:
    """Whether ROS only simulates it, and what to know before it moves. Raises OSError or
    ValueError."""
    try:
        return arm.connect().simulated, arm.read().notes
    finally:
        arm.disconnect()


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
    device: str | None = None,
) -> Run:
    """Say what is about to happen, ask, and do it."""
    holds = still_holds(mine.robot, config.port)
    with looking(skill, config, mine) as eyes:
        as_in_training(skill, folder, eyes, say)
        mine = still_there(eyes, mine, say)
        speed = speed_for(skill, folder, mine)
        say(about_to(skill, folder, mine, config, speed, level, holds=holds))
        in_place = holds or not mine.robot.profile.controller.guesses
        if level is Level.VERIFIED and speed == 1 and in_place:
            need_a_person()
        else:
            ask_to_begin()
        say("")
        options = Options(
            speed=speed, calibration=mine.calibration, simulated=mine.simulated, device=device
        )
        limp = not holds and not is_in_ros(mine.robot)
        return perform(arm, mine, folder, skill, params, options, eyes, say, stop, limp=limp)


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
    if mine.simulated:
        return 1.0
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


def at_a_terminal() -> bool:
    return sys.stdin.isatty() and sys.stdout.isatty()


def need_a_person() -> None:
    if not at_a_terminal():
        raise words.stop(
            "The arm would move now, and a person has to agree to that. Run this command yourself, "
            "in a terminal, and stay beside the arm.",
            words.SAFETY,
        )


def still_holds(robot: Robot, port: str) -> bool:
    """Whether an arm with hobby servos holds itself since the last time. If not, it is limp for
    sure after this, and someone can bring it to its home pose."""
    if not robot.profile.controller.guesses:
        return False
    need_a_person()
    try:
        return not make_limp(port, servos_of(robot), unless_it_holds=True)
    except (OSError, ValueError) as error:
        raise words.stop(str(error), words.HARDWARE) from None
    except KeyboardInterrupt:
        raise words.stop("Nothing has moved.", words.STOPPED) from None


def make_limp(port: str, servos: Sequence[PwmServo], *, unless_it_holds: bool = False) -> bool:
    """Returns whether the arm is limp now. Raises OSError or ValueError."""
    with contextlib.closing(Link(port)) as board:
        board.meet()
        on = Status.read(board.ask(Kind.GET_STATE)).on
        if on and not any(on):
            return True
        # The board can't notice that its servos have lost their power. Someone who looks can.
        question = "\nThe arm was left switched on the last time. Does it hold itself up now?"
        if unless_it_holds and on and all(on) and choose(question, ["yes", "no"]) == "yes":
            return False
        typer.echo(IT_FALLS)
        keys.ask("Press Enter.")
        let_go(board, servos)
    return True


def stop(*, release: bool, yes: bool, config: own.Config | None, robot: Robot | None) -> None:
    """The arm stops first, before any question."""
    in_ros = robot is not None and is_in_ros(robot)
    asked, release = release, release and not in_ros
    at_once = release and (yes or not sys.stdin.isatty())
    what = _order("release" if at_once else "stop")
    if what:
        typer.echo(f"Stopped {what}. {LIMP if at_once else 'The arm stands still.'}")
    elif not (release and config and robot):
        typer.echo(f"Nothing that {APP_NAME} started is moving an arm.")
        if config and robot and not in_ros:
            typer.echo(how_to_let_go(robot))
    if asked and in_ros:
        typer.echo(NOT_LIMP)
    if not (release and config and robot) or (what and at_once):
        return
    guesses = robot.profile.controller.guesses
    if not at_once:
        limp = "The arm goes limp now, and drops what it holds. Hold it by the upper arm."
        typer.echo(IT_FALLS if guesses else limp)
        keys.ask("Press Enter to let go of it.")
    if at_once or not _order("release"):  # the program that moved it may have ended by now
        # This has to work with a servo that is too hot, and with a wrong calibration. So it asks
        # nothing, and only switches the motors off.
        try:
            _let_go(robot, config.port)
        except (OSError, ValueError) as error:
            first = "Keep your hands away" if guesses else "Hold the arm"
            why = f"{error} {first}, and switch off its power."
            raise words.stop(why, words.HARDWARE) from None
    typer.echo(LIMP)


def _let_go(robot: Robot, port: str) -> None:
    if robot.profile.controller.guesses:
        with contextlib.closing(Link(port)) as board:
            board.meet()
            let_go(board, servos_of(robot))
        return
    with contextlib.closing(Fitting(robot, port)) as fitting:
        fitting.let_go()


def is_in_ros(robot: Robot) -> bool:
    return robot.profile.controller.backend == "ros2"


def how_to_let_go(robot: Robot) -> str:
    if is_in_ros(robot):
        return HOLDS
    return LET_GO + POWER_IS_BACK if robot.profile.controller.guesses else LET_GO


def stay(robot: Robot, *, holds: bool) -> str:
    """What to do while the motors are switched on, or if it `holds` itself already."""
    if is_in_ros(robot):
        return IT_IS_ON
    if not robot.profile.controller.guesses:
        return STAY
    return IT_STAYS if holds else STAY_AWAY.format(shown=SHOWN)


def _order(what: remote.Order) -> str | None:
    try:
        return remote.order(what)
    except remote.NoReaction:
        raise words.stop(
            "The arm hasn't confirmed the stop. Switch off its power now.", words.HARDWARE
        ) from None


def trials(skill: Skill, folder: Path, robot: Robot) -> Trials:
    """How often exactly this skill worked in real tests on this kind of arm."""
    runs = [run for run in _here(skill, folder, robot) if run.test]
    return Trials(sum(bool(run.result and run.result.success) for run in runs), len(runs))


def known(skill: Skill, folder: Path, robot: Robot) -> str:
    """What real arms have shown so far about exactly this skill."""
    name, runs = robot.profile.display_name, _here(skill, folder, robot)
    tested = trials(skill, folder, robot)
    only = isinstance(skill, LearnedSkill) and skill.trained_on.simulated
    pictures = f" {ONLY_SIMULATED}" if only else ""
    if tested.total:
        return f"On a real {name}, it worked in {tested} trials.{pictures}"
    pictures += " Untested on hardware." if only else ""
    worked = sum(bool(run.result and run.result.success) for run in runs)
    once = f" You have run it here, and it worked {worked} of {len(runs)} times." if runs else ""
    return f"Nobody has tested it on a real {name}.{once}{pictures}"


def simulated_trials(skill: Skill, folder: Path, robot: Robot) -> Trials:
    """The same in the simulated tests of whoever uses this ropaca, seen by the camera."""
    runs = _here(skill, folder, robot, simulated=True)
    counted = [run for run in runs if run.test and not run.true_positions]
    return Trials(sum(bool(run.result and run.result.success) for run in counted), len(counted))


def _here(skill: Skill, folder: Path, robot: Robot, *, simulated: bool = False) -> list[Run]:
    """Its real runs on this kind of arm that count, the oldest first, or its simulated ones.
    Another skill can have the same name and version, so its files have to be the same too."""
    runs = [
        run
        for run in reversed(list(recorder.newest()))
        if run.simulated == simulated
        and not run.invalid
        and (run.skill, run.skill_version) == (skill.name, skill.version)
        and _same_kind(run, robot)
    ]
    now = library.fingerprint(folder) if runs else ""
    return [run for run in runs if run.skill_hash == now]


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


def still_there(
    eyes: Mapping[str, cameras.Webcam], mine: Mine, say: Callable[[str], None], *, ask: bool = True
) -> Mine:
    """The same arm, with the places that its cameras have now. Raises OSError as `settle` does."""
    for role, webcam in eyes.items():
        if note := settle(role, webcam, ask=ask):
            say(note)
    now = own.calibration()
    return replace(mine, calibration=_fingerprint(now), cameras=now.cameras) if now else mine


def settle(role: str, webcam: cameras.Webcam, *, ask: bool) -> str:
    """Look whether a camera was moved since it was calibrated. If something was, only someone who
    was there can say what, so `ask` them, and save it. Returns what they should know.

    Raises OSError, with a sentence, if nobody knows where the camera is now.
    """
    before = webcam.place
    assert before  # noqa: S101 - it is calibrated
    note = ""
    while True:
        try:
            found = _look(webcam)
        except NotSeen as error:
            note = f"{error}, so nobody notices if the {role} camera was moved."
            break
        except NotGoodEnough as error:
            raise OSError(
                f"The {role} camera or the printed sheet was moved, and this picture doesn't show "
                f"how far. {error} Leave the sheet where it is, and begin again."
            ) from None
        if found is None:
            break
        if not (ask and at_a_terminal()):
            raise OSError(
                f"The {role} camera or the printed sheet was moved. End this, run `{APP_NAME} "
                "doctor` in a terminal, which asks about that, and begin again."
            )
        # Then once more from the beginning. Someone may have touched the camera meanwhile.
        webcam.place = _what_was_moved(role, webcam.place or before, found)
    if webcam.place != before and (calibration := own.calibration()):
        places = {**calibration.cameras, role: webcam.place}
        own.save(calibration.model_copy(update={"cameras": places}))
        typer.echo(
            "Saved. Nobody has checked it with the arm, so each robot skill is slow again until it "
            "has worked once."
        )
    return note


def _look(webcam: cameras.Webcam) -> Moved | None:
    """Raises NotGoodEnough as `moved` does."""
    place = webcam.place
    assert place  # noqa: S101 - as above
    image, first = webcam.picture()
    taken = first
    while True:
        try:
            return moved(see(image), place)
        except NotSeen:
            if place.sheet is None or taken > first + cameras.WAKES:
                raise
        image, taken = webcam.picture(after=taken)


def _what_was_moved(role: str, before: own.CameraPlace, found: Moved) -> own.CameraPlace:
    turned = 2 * math.acos(min(1, abs(np.dot(before.rotation, found.camera.rotation))))
    by = _by(math.dist(before.position_mm, found.camera.position_mm), math.degrees(turned))
    try:
        if found.sheet and found.sheet.sheet and before.sheet:
            old, new = before.sheet, found.sheet.sheet
            turned = abs(math.remainder(new.turn_deg - old.turn_deg, 360))
            sheet = _by(math.dist(old.position_mm, new.position_mm), turned)
            typer.echo(WHICH.format(role=role, camera=by, sheet=sheet))
            answer = choose("What was moved?", ["camera", "sheet", "unsure"])
        else:
            typer.echo(ONLY_THE_CAMERA.format(role=role, camera=by))
            question = "Does it still lie exactly where it was? If you don't know, say no."
            answer = "camera" if choose(question, ["yes", "no"]) == "yes" else "unsure"
    except KeyboardInterrupt:
        why = "\nNothing was saved, and the arm hasn't moved."
        raise words.stop(why, words.STOPPED) from None
    if answer == "camera":
        return found.camera
    if answer == "sheet" and found.sheet:
        return found.sheet
    raise OSError(
        f"Then nobody knows where the {role} camera is, and the arm would miss things. Run "
        f"`{APP_NAME} calibrate {role}`."
    )


def _by(mm: float, degrees: float) -> str:
    far = f"about {mm / 10:.0f} cm" if mm >= 10 else "less than 1 cm"
    return f"{far}, and turned by about {degrees:.0f}°"


def as_in_training(
    skill: Skill, folder: Path, eyes: Mapping[str, Camera], say: Callable[[str], None]
) -> None:
    """Show what each camera sees now, mixed with a picture from the training if the skill has one,
    until someone has put everything where it was then."""
    if not isinstance(skill, LearnedSkill):
        return
    for role, file in skill.trained_on.reference_images.items():
        need_a_person()
        cv2 = cameras.opencv()
        before = cv2.imread(str(folder / file), cv2.IMREAD_COLOR_RGB)
        if before is None:
            raise words.stop(f"There is no picture {folder / file}.", words.WRONG_USAGE)
        say(f"\n{AS_IN_TRAINING.format(role=role)}")
        try:
            ask_beside_a_film(
                "Press Enter when both look the same and your hands are away.",
                eyes[role],
                functools.partial(blended, before=before),
                lambda at: say(f"The picture is at {at}"),
            )
        except KeyboardInterrupt:
            raise words.stop("Nothing has moved.", words.STOPPED) from None


def blended(view: View, before: NDArray[np.uint8]) -> NDArray[np.uint8]:
    """Half of what the camera sees, and half of a picture from before."""
    cv2, (height, width, _) = cameras.opencv(), view.image.shape
    # Another shape gets distorted here, but then the model refuses this camera's pictures anyway.
    same_size = cv2.resize(before, (width, height))
    mixed: NDArray[np.uint8] = cv2.addWeighted(view.image, 0.5, same_size, 0.5, 0)
    return mixed


def ask_beside_a_film(
    question: str,
    webcam: Camera,
    draw: Callable[[View], NDArray[np.uint8]],
    announce: Callable[[str], None],
) -> None:
    """Until it is answered, the browser shows what `draw` makes of the camera's pictures."""
    over = threading.Event()
    with Page(announce) as page:

        def film() -> None:
            while not over.is_set():
                try:
                    page.show(draw(webcam.take()))
                except OSError:  # the run says so
                    return

        thread = threading.Thread(target=film, daemon=True)
        thread.start()
        try:
            keys.ask(question)
        finally:
            over.set()
            thread.join()


def about_to(
    skill: Skill,
    folder: Path,
    mine: Mine,
    config: own.Config,
    speed: float,
    level: Level,
    *,
    holds: bool,
) -> str:
    robot, name = mine.robot, mine.robot.profile.display_name
    slow = "" if speed == 1 else ", until this version of the skill has worked once on this arm"
    if speed > min((run.speed for run in _here(skill, folder, robot)[-1:]), default=speed):
        slow = ". That is up to four times as fast as the last time"
    lines = [
        "",
        f"  Skill   {skill.name} {skill.version}: {skill.description}",
        f"  Arm     {name} on {config.port}. {mine.what}.",
        f"  Speed   at most {speed:.0%} of what the arm may do{slow}",
    ]
    if skill.setup:
        lines.append(f"  First   {skill.setup.text}")
    lines += ["", *mine.notes]
    often = "It often fails. " if level is Level.UNRELIABLE else ""
    lines += [
        f"{often}{known(skill, folder, robot)} "
        f"`{APP_NAME} run {skill.name} --sim` shows it in simulation.",
        *_seen_from_elsewhere(skill, mine),
        f"The arm goes to its home pose, and then the skill begins. {stay(robot, holds=holds)}",
        f"The space bar and Ctrl+C stop it, and so does `{APP_NAME} stop` in another terminal.",
        "",
    ]
    return "\n".join(lines)


def _seen_from_elsewhere(skill: Skill, mine: Mine) -> list[str]:
    """Some networks always get a picture from the same place, wherever the camera stands."""
    if not (isinstance(skill, LearnedSkill) and skill.trained_on.area):
        return []
    [role] = skill.model.inputs.images
    _, place, _ = standard.camera(skill.trained_on.area)
    away = math.dist(place, np.array(mine.cameras[role].position_mm) / 1000)
    return [
        f"The network knows the table from a place that is {away * 100:.0f} cm from your {role} "
        f"camera.\n{APP_NAME} turns each picture into one from there. The further that is, the "
        "less exact it gets."
    ]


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
