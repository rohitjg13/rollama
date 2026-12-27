"""Sets up an arm that runs in ROS 2. ropaca moves nothing here.

ROS knows how the arm is built. What it doesn't know, a person has to say. ropaca only suggests what
it sees in the arm's own model, and nothing is used before someone has agreed to it.
"""

import base64
import contextlib
import functools
import math
from collections.abc import Callable, Sequence
from datetime import UTC, datetime

import numpy as np
import typer

from ropaca import APP_NAME, bridge, frames, library, own
from ropaca.bridge import Controller, Done, Here, Look, Piece, Read, Use, Where
from ropaca.cli import keys, words
from ropaca.cli.homemade import Answers, ask_for_a_name, forget_the_old_one
from ropaca.cli.wizard import FILES, choose
from ropaca.draft import AXES, CantUse, Draft, Fingers, Known, Tip
from ropaca.kinematics import Kinematics
from ropaca.robot import Robot
from ropaca.ros2 import LOOKING, Link, warning
from ropaca.safety.obstacles import Obstacles
from ropaca.schemas import FileError

PORT = "ROS 2"  # where the arm is, as far as the config is concerned
SLANTED = 20  # degrees

BEFORE = f"""
Setting up an arm that runs in ROS 2. This takes about ten minutes. {APP_NAME} asks ROS about the
arm, and you for the rest. It doesn't move anything.

Nobody has tried this on a real arm yet. It is untested on hardware.

  - Start the arm in ROS as always. It has to use ros2_control and a joint_trajectory_controller.
  - In another terminal where ROS works, start {APP_NAME}'s bridge: ros2 run {APP_NAME}_ros bridge
  - Have the arm's emergency stop in reach. {APP_NAME} can't switch its motors off.
  - Everything in the same ROS network can move the arm too, and {APP_NAME} can't prevent that. So
    end what you don't need, such as MoveIt.

{APP_NAME} is not a certified safety system. Read this once: {FILES}/SAFETY.md
"""
HOME = """
Now the pose from which the arm always starts, its home pose. Bring it there with the arm's own
controls: the gripper in front of the arm, pointing straight down, well above the place where it
will work. If a camera will stand across the table, it has to see the table past the arm.
"""
TIPS = """
Next, the point between the tips of the closed fingers. Everything that {app} grasps is there. It
is measured from the link {link}, along that link's own axes.
"""
AFTER = f"""
{{name}} is set up. When you are ready, in this order:

  {APP_NAME} doctor      checks the connection
  {APP_NAME} control     moves it with the keyboard, slowly
  {APP_NAME} run wave    runs the first robot skill

From now on, `run` and `test` move this arm. With --sim, {APP_NAME} simulates it instead.
Its profile is in {{folder}}
You can correct it there. {APP_NAME} may use everything that the arm reaches above the table. If a
part of that is off limits, make `workspace_mm` smaller.
"""


def setup() -> None:
    """Raises OSError or ValueError, with a sentence for the user."""
    typer.echo(BEFORE)
    keys.ask("Press Enter once all of that is done.")
    answers = Answers()
    with contextlib.closing(Link()) as link:
        there = link.ask(bridge.Robot, lambda number: Look(number=number), LOOKING)
        typer.echo(f"\nConnected to ROS 2 {link.ros.capitalize()}.")
        if there.simulated:
            typer.echo("ROS only simulates this arm: no real motors are behind it.")
        arm = _pick("arm", there.controllers, lambda it: it.type == bridge.TRAJECTORIES, 2)
        hand = _pick("gripper", there.controllers, lambda it: it.type in bridge.GRIPPERS, 1)
        typer.echo(HOME)
        keys.ask("Press Enter once it is there and stands still.")
        joints, gripper = arm.joints, hand.joints[0]
        link.ask(
            Done,
            lambda number: Use(
                number=number,
                joints=joints,
                controller=arm.name,
                gripper=gripper,
                gripper_controller=hand.name,
            ),
            LOOKING,
        )
        here = link.ask(Here, lambda number: Where(number=number))
        if here.others:
            typer.echo(f"\n{warning(here.others)}")
        typer.echo("\nReading the arm's model from ROS.")
        home = dict(zip(joints, here.joints, strict=True))
        try:
            draft = Draft(there.urdf, joints, gripper, home, lambda file: _read(link, file))
        except CantUse as error:
            raise words.stop(f"\n{error}", words.NOT_COMPATIBLE) from None
    if draft.fixed:
        typer.echo(f"{APP_NAME} won't move these joints: {', '.join(draft.fixed)}.")

    name = ask_for_a_name(answers)
    fingers = _ask_about_the_fingers(draft)
    above = _number("How many mm is the arm's own base above the table?", 0, -2000, 2000)
    payload = _number(
        "How many grams may it carry, beside the gripper? The maker says that.", None, 0, 100_000
    )
    fastest = min(math.degrees(draft.speeds[joint]) or 60 for joint in draft.joints)
    speed = _number(
        "How many degrees a second may a joint turn at most? Begin slowly.",
        min(60, fastest),
        1,
        720,
    )
    accel = _number(
        "How quickly may it get faster, in degrees a second for each second? If you don't know, "
        "press Enter.",
        4 * speed,
        1,
        10_000,
    )
    version = forget_the_old_one(name)
    while True:
        tip = _ask_about_the_tip(draft, fingers)
        known = Known(
            name=name,
            display_name=name,
            arm_controller=arm.name,
            gripper_controller=hand.name,
            tip=tip,
            fingers=fingers,
            above_mm=above,
            payload_g=payload,
            speed_dps=speed,
            accel_dps2=accel,
            version=version,
        )
        robot = draft.write(library.own_arms() / name, known)
        if _is_at_the_tips(robot):
            break
    _check_the_home_pose(robot)
    typer.echo(
        f"\nLook at what came out of it, in another terminal: `{APP_NAME} control --sim --arm "
        f"{name}`\nTurn each joint a little, and open and close the gripper."
    )
    if choose("Does it look and move like yours?", ["yes", "no"]) == "no":
        raise words.stop(
            f"Then {APP_NAME} won't move the real one. Begin again, or correct {robot.file}, and "
            "then begin again.",
            words.HARDWARE,
        )
    own.save(own.Calibration(arm_model=name, made=datetime.now(UTC)))
    own.save(own.Config(arm=name, port=PORT))
    typer.echo(AFTER.format(name=name, folder=robot.file.parent))


# --- What ROS knows -----------------------------------------------------------------------------


def _pick(
    what: str, there: Sequence[Controller], fits: Callable[[Controller], bool], joints: int
) -> Controller:
    """The controller for this. An arm has several joints, and a gripper one."""
    found = [
        each
        for each in there
        if fits(each) and each.active and (len(each.joints) == 1) == (joints == 1)
    ]
    if not found:
        states = [
            f"  {each.name}: {each.type}, {'active' if each.active else 'not active'}, "
            f"{len(each.joints)} joints"
            for each in there
        ]
        one = "one joint" if joints == 1 else "several joints"
        wanted = " or a ".join(bridge.GRIPPERS if joints == 1 else (bridge.TRAJECTORIES,))
        raise ValueError(
            f"\nROS has no controller for the {what} that {APP_NAME} could use. It needs an active "
            f"one with {one}: a {wanted}. There is:\n" + "\n".join(states or ["  none"]) + "\n"
        )
    if len(found) == 1:
        typer.echo(f"The {what}: {found[0].name}, with {', '.join(found[0].joints)}")
        return found[0]
    names = [each.name for each in found]
    return found[names.index(choose(f"Which one is the {what}?", names))]


def _read(link: Link, file: str) -> bytes:
    data, last = b"", False
    while not last:
        ask = functools.partial(Read, file=file, start=len(data))
        piece = link.ask(Piece, lambda number, ask=ask: ask(number=number), LOOKING)  # type: ignore[misc]
        data, last = data + base64.b64decode(piece.data), piece.last
    return data


# --- What only a person knows -------------------------------------------------------------------


def _number(question: str, usual: float | None, least: float, most: float) -> float:
    while True:
        said = keys.ask(question if usual is None else f"{question} [{usual:g}]").strip()
        if not said and usual is not None:
            return usual
        with contextlib.suppress(ValueError):
            if least <= (value := float(said.replace(",", "."))) <= most:
                return value
        typer.echo(f"That has to be a number from {least:g} to {most:g}.")


def _ask_about_the_fingers(draft: Draft) -> Fingers:
    guess = draft.suggest_fingers()
    unit, verb = ("degrees", "turns") if draft.turns else ("mm", "slides")
    typer.echo(
        f"\nThe gripper's joint {draft.gripper} {verb}. The numbers in brackets are guesses from "
        "the arm's\nmodel. Press Enter if they are right."
    )
    ends = [each * (math.degrees(1) if draft.turns else 1000) for each in draft.finger_range]
    low, high = min(ends) - 0.05, max(ends) + 0.05
    while True:
        closed = _number(
            f"Where is it when the gripper is closed, in {unit}?", guess.closed, low, high
        )
        opened = _number(f"And as wide open as it should go, in {unit}?", guess.opened, low, high)
        if closed != opened:
            break
        typer.echo("That is the same place twice.")
    wide = _number(
        "How many mm are between the fingertips then?", guess.opening_mm or None, 1, 1000
    )
    return Fingers(closed, opened, wide)


def _ask_about_the_tip(draft: Draft, fingers: Fingers) -> Tip:
    guess = draft.suggest_tip(draft.hand, fingers)
    typer.echo(TIPS.format(app=APP_NAME, link=guess.link))
    out = _axis("Which of its axes points out of the gripper?", guess.out, list(AXES))
    along = guess.along if guess.along[1] != out[1] else ("+x" if out[1] != "x" else "+y")
    others = [axis for axis in ("+x", "+y", "+z") if axis[1] != out[1]]
    along = _axis("Along which one do the fingers close?", along, others)
    while True:
        x, y, z = guess.mm
        said = keys.ask(f"Where is the point, as x y z in mm? [{x:g} {y:g} {z:g}]").strip()
        if not said:
            return Tip(guess.link, out, along, guess.mm)
        with contextlib.suppress(ValueError):
            x, y, z = (float(each) for each in said.replace(",", " ").split())
            if max(map(abs, (x, y, z))) <= 1000:
                return Tip(guess.link, out, along, (x, y, z))
        typer.echo("That has to be three numbers with spaces between them, such as 0 0 103.")


def _axis(question: str, usual: str, choices: Sequence[str]) -> str:
    while True:
        said = keys.ask(f"{question} {'/'.join(choices)} [{usual}]").strip().lower() or usual
        said = said if said[:1] in "+-" else f"+{said}"
        if said in choices:
            return said


def _is_at_the_tips(robot: Robot) -> bool:
    """Whether the point is where the fingers end in the arm's model, or someone says so anyway."""
    more = 1000 * robot.fingertips
    if abs(more) <= 10:
        return True
    where = "beyond" if more > 0 else "before"
    typer.echo(f"\nIn the arm's model, the fingers end {abs(more):.0f} mm {where} that point.")
    return choose("Is the point right all the same?", ["yes", "no"]) == "yes"


def _check_the_home_pose(robot: Robot) -> None:
    again = "Choose another home pose, and begin again."
    try:
        Obstacles(robot)
    except FileError as error:
        why = error.problems[0].problem
        raise words.stop(
            f"\n{why} {again} Or is the number of mm above the table wrong?", words.HARDWARE
        ) from None
    rotation = Kinematics(robot).tool(robot.home).rotation
    assert rotation is not None  # noqa: S101 - it always says that
    off = math.degrees(math.acos(np.clip(-frames.matrix(rotation)[2, 2], -1, 1)))
    if off > SLANTED:
        typer.echo(
            f"\nIn this home pose, the hand points {off:.0f} degrees away from straight down."
        )
        if choose("Go on all the same?", ["yes", "no"]) == "no":
            raise words.stop(again, words.STOPPED)
