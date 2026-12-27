"""Sets up a real arm, step by step, with someone who has never done this. Its motors stay off."""

import math
import sys
import threading
import time
from collections.abc import Callable, Iterable, Mapping
from dataclasses import replace
from datetime import UTC, datetime

import typer

from ropaca import APP_NAME, own
from ropaca.calibration import NotGoodEnough, touch
from ropaca.calibration.touch import Mistaken
from ropaca.cli import keys, words
from ropaca.kinematics import Kinematics
from ropaca.robot import Robot
from ropaca.serial_bus import TURN, Encoders
from ropaca.serial_bus.bus import ports
from ropaca.serial_bus.fitting import ENOUGH, TOO_MUCH, Fitting, Part
from ropaca.types import Array

# With less than this part of its range, someone has forgotten a joint or one of its ends.
FORGOTTEN = 0.6

# Metres, with the long side first.
PAPER = {"A4": (0.297, 0.210), "Letter": (0.2794, 0.2159)}
# A small arm can't reach all corners of a whole sheet. This is how far away the sheet lies, and how
# much of the arm's reach is easy to use.
HAND_WIDTH, EASY = 0.12, 0.9
FOLDED = (
    "",
    "Fold it in half, because the whole one is too large for this arm. ",
    "Fold it in half twice, because the whole one is too large for this arm. ",
)

FILES = f"https://github.com/rohitjg13/{APP_NAME}/blob/main"
BEFORE = f"""
Setting up {{name}}. This takes about ten minutes, and the arm's motors are switched off: you move
it with your hands, and {APP_NAME} watches.

Nobody has tried this on a real arm yet. It is untested on hardware, so go through this list next to
it: {FILES}/docs/hardware-checklist-so101.md

  - Fix the arm to the table, and clear away what it could hit.
  - Have a switch in reach that cuts the power to its motors. Without power, the arm falls down.
  - Make sure that the power supply fits the servos. Some are made for 12 V. Others look just the
    same, but are made for 7.4 V and get 5 V, and 12 V would destroy them. The label or the seller
    says which ones you have.
  - Keep hands and faces away from it once it moves by itself. Never use it around children, or on
    people or animals.

{APP_NAME} is not a certified safety system. Read this once: {FILES}/SAFETY.md
"""
AFTER = f"""
The arm is set up. It hasn't moved by itself yet. When you are ready, in this order:

  {APP_NAME} doctor      checks it once more
  {APP_NAME} control     moves it with the keyboard, slowly
  {APP_NAME} run wave    runs the first robot skill
  {APP_NAME} calibrate   finds out where a camera stands, for robot skills that have to see

From now on, `run` and `test` move this arm. With --sim they go on using a simulated one.

An arm can only start near its home pose. There, its hand is about {{high:.0f}} cm above the table
and {{far:.0f}} cm in front of its base. `{APP_NAME} control --sim` shows it. Bring the arm there by
hand first.
"""


def setup(name: str, robot: Robot, port: str | None) -> None:
    typer.echo(BEFORE.format(name=f"an arm of the type {robot.profile.display_name}"))
    keys.ask("Press Enter once all of that is done.")
    port = port or choose_port("arm")
    fitting = Fitting(robot, port)
    try:
        _find_servos(fitting)
        typer.echo("\nHold the arm by its upper arm. If it is stiff, it goes limp now.")
        keys.ask("Press Enter once you hold it.")
        volts = fitting.begin()
        typer.echo(f"All {len(fitting.parts)} servos answer, and get {volts:.1f} V.")
        encoders = _measure(fitting)
        encoders, errors = _check_with_a_sheet(fitting, robot, encoders)
        ends = fitting.ends(encoders)
        save(fitting, encoders, ends)
    finally:
        fitting.close()
    joints = [joint.name for joint in robot.profile.joints]
    own.save(
        own.Calibration(
            arm_model=robot.profile.model,
            made=datetime.now(UTC),
            zeros=dict(zip(joints, encoders.zeros, strict=True)),
            gripper_closed=encoders.closed,
            gripper_open=encoders.open,
            ends_deg=ends,
        )
    )
    before = own.config()
    cameras = before.cameras if before and before.arm == name else {}
    own.save(own.Config(arm=name, port=port, cameras=cameras))
    typer.echo(f"At the corners, the fingertips are at most {max(errors):.0f} mm off.")
    home = Kinematics(robot).tool(robot.home).position
    typer.echo(AFTER.format(high=100 * home[2], far=100 * home[0]))


def save(fitting: Fitting, encoders: Encoders, ends: Mapping[str, tuple[float, float]]) -> None:
    try:
        fitting.save(encoders, ends)
    except (OSError, KeyboardInterrupt) as error:
        raise words.stop(
            f"{str(error) or 'You stopped it.'} Some servos have new settings now and others "
            f"don't, so {APP_NAME} won't move this arm. Run `{APP_NAME} setup` again.",
            words.HARDWARE,
        ) from None


# --- The steps --------------------------------------------------------------------------------


def choose_port(what: str) -> str:
    while not (found := ports()):
        keys.ask(
            f"\nNo {what} is plugged in. Connect its USB cable, and press Enter. Some cables only "
            "charge, so\ntry another one if nothing changes. Ctrl+C ends this."
        )
    names = list(found)
    if len(names) == 1:
        typer.echo(f"\nSomething is plugged in at {names[0]}.")
        return names[0]
    typer.echo(f"\nSeveral things are plugged in. Which one is the {what}?\n")
    for i, name in enumerate(names, 1):
        typer.echo(f"  {i}  {name}  {found[name]}")
    typer.echo("\nIf you don't know, unplug it, and see which one is missing next time.")
    return names[int(choose("Its number", [str(i) for i in range(1, len(names) + 1)])) - 1]


def _find_servos(fitting: Fitting) -> None:
    while missing := fitting.missing():
        if len(missing) == len(fitting.parts):
            typer.echo("\nNone of the servos answers. Is the power on? USB alone isn't enough.")
        else:
            silent = ", ".join(f"{part.name} ({part.servo.id})" for part in missing)
            typer.echo(f"\nThese servos don't answer: {silent}. Is a cable loose?")
        typer.echo(
            "Or has nobody used this arm before? New servos all have the same number, and each one "
            'needs its own first.\nIf it was only a cable, type "look".'
        )
        if choose("Look again, or number the servos?", ["look", "number"]) == "number":
            _number(fitting)


def _number(fitting: Fitting) -> None:
    for part in reversed(fitting.parts):
        typer.echo(
            f"\nSwitch the power off. Connect only the servo of the {part.name} to the board, and "
            "no other. Switch the power on again."
        )
        while True:
            keys.ask("Then press Enter. It takes a few seconds.")
            try:
                fitting.number(part)
            except OSError as error:
                typer.echo(str(error))
            else:
                typer.echo(f"The {part.name} is number {part.servo.id} now.")
                break
    typer.echo("\nSwitch the power off, connect all the servos again, and switch it on.")
    keys.ask("Then press Enter.")


def _measure(fitting: Fitting) -> Encoders:
    with_ends = [part for part in fitting.parts if not part.by_eye]
    typer.echo(
        "\nTake each joint of the arm, one after another, gently all the way to one end and then "
        "to\nthe other. Do the same with the gripper. Press Enter once they are all done."
    )
    if later := " and the ".join(part.name for part in fitting.parts if part.by_eye):
        typer.echo(f"The {later} has no ends, so that comes later.")
    typer.echo("")
    while True:
        watch(fitting, lambda: [_progress(part) for part in with_ends])
        if all(_been_everywhere(part) for part in with_ends):
            break
        typer.echo("")
    for part in fitting.joints:
        if part.by_eye:
            typer.echo(f"\n{part.by_eye}")
            watch(fitting, lambda: ["Then press Enter."])
            part.marked = part.now
    typer.echo("\nNow press the gripper's fingers together.")
    while True:
        watch(fitting, lambda: ["Then press Enter."])
        try:
            return fitting.encoders()
        except ValueError as error:
            typer.echo(str(error))


def _progress(part: Part) -> str:
    done = min(1.0, part.turned / (1 if part.name == "gripper" else ENOUGH))
    bar = "#" * round(20 * done)
    return f"  {part.name:<16} {bar:<20} {'done' if done == 1 else f'{done:4.0%}'}"


def _been_everywhere(part: Part) -> bool:
    if part.turned > TOO_MUCH and part.name != "gripper":  # which often opens further
        raise words.stop(
            f"The {part.name} turned much further than it can on this type of arm. Is it a "
            "different one? Or its servo slips on its axis: tighten its screws. Nothing was saved.",
            words.HARDWARE,
        )
    if part.name == "gripper" and part.turned < 1:  # or its motor would push against its end
        typer.echo("The gripper hasn't been wide open yet. Open it as far as it goes.")
        return False
    if part.turned >= ENOUGH:
        return True
    if part.turned < FORGOTTEN:
        typer.echo(f"The {part.name} hasn't been to both of its ends yet.")
        return False
    typer.echo(f"The {part.name} only turned {part.turned:.0%} as far as others of its type.")
    return choose("Is that really as far as it goes?", ["yes", "no"]) == "yes"


def _check_with_a_sheet(
    fitting: Fitting, robot: Robot, encoders: Encoders
) -> tuple[Encoders, Iterable[float]]:
    """Its corners show whether all of that is right, and make it more exact."""

    def touch(corner: str) -> Array:
        typer.echo(f"\nTouch {corner}, and hold still.")
        watch(fitting, lambda: ["Then press Enter."])
        return fitting.angles(encoders)

    try:
        found = touch_corners(robot, lay_a_sheet(robot), touch)
    except Mistaken as error:
        raise words.stop(f"\n{error}\nNothing was saved. Begin again.", words.HARDWARE) from None
    return shifted(encoders, fitting, found.shift), found.errors_mm.values()


def lay_a_sheet(robot: Robot) -> dict[str, tuple[float, float]]:
    """Has someone lay an empty sheet of paper in front of the arm, and returns its corners."""
    typer.echo("\nNow a check, for which you need an empty sheet of paper.")
    wide, deep = PAPER[choose("Which paper is it?", list(PAPER))]
    folds, reach = 0, EASY * Kinematics(robot).furthest()
    while math.hypot(HAND_WIDTH + deep, wide / 2) > reach and folds + 1 < len(FOLDED):
        wide, deep, folds = deep, wide / 2, folds + 1
    typer.echo(
        f"\n{FOLDED[folds]}Lay it in front of the arm, a hand's width away,\nwith a long side "
        "towards the arm. Tape it to the table."
    )
    left, right = wide / 2, -wide / 2
    return {
        "the near left corner": (0.0, left),
        "the near right corner": (0.0, right),
        "the far right corner": (deep, right),
        "the far left corner": (deep, left),
    }


def touch_corners(
    robot: Robot, corners: Mapping[str, tuple[float, float]], touch_it: Callable[[str], Array]
) -> touch.Touched:
    """`touch_it` lets someone touch a corner, and returns the angles of the joints. Raises Mistaken
    if one of the joints was measured the wrong way round."""
    kinematics, touches = Kinematics(robot), dict[str, Array]()
    typer.echo(
        "\nKeep the gripper closed, and put its fingertips exactly on each corner. Left and right "
        "are as\nseen from behind the arm."
    )
    again = list(corners)
    while True:
        for corner in again:
            touches[corner] = touch_it(corner)
        try:
            return touch.fit(kinematics, touches, corners)
        except Mistaken as error:
            if error.joint is not None:
                raise
            typer.echo(f"\n{error}")
            again = [error.letter] if error.letter else list(corners)
        except NotGoodEnough as error:
            typer.echo(f"\n{error}")
            again = list(corners)


def shifted(encoders: Encoders, fitting: Fitting, shift: Array) -> Encoders:
    """The zero points once the joints read this much more, in radians."""
    zeros = [
        round(zero - part.sign * more * TURN / math.tau) % TURN
        for zero, part, more in zip(encoders.zeros, fitting.joints, shift, strict=True)
    ]
    return replace(encoders, zeros=zeros)


# --- Talking ------------------------------------------------------------------------------------


def watch(fitting: Fitting, lines: Callable[[], list[str]]) -> None:
    """Follow the arm and show these lines, until someone presses Enter."""
    enter = threading.Event()
    shown = lines()
    with keys.pressed(lambda key: enter.set() if key in "\r\n" else None):
        typer.echo("\n".join(shown))  # from now on, Enter counts
        while not enter.is_set():
            fitting.look()
            if (new := lines()) != shown:
                shown = new
                up = f"\x1b[{len(shown)}F"
                sys.stdout.write(up + "".join(f"\x1b[2K{line}\n" for line in shown))
                sys.stdout.flush()
            time.sleep(0.01)
        fitting.look()


def choose(question: str, answers: list[str]) -> str:
    """One of these answers, or how it begins."""
    while True:
        said = keys.ask(f"{question} [{'/'.join(answers)}]").strip().lower()
        fitting = [answer for answer in answers if said and answer.lower().startswith(said)]
        exact = [answer for answer in fitting if answer.lower() == said]
        if len(exact or fitting) == 1:
            return (exact or fitting)[0]
