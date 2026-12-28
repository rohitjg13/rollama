"""How ropaca talks in the terminal."""

import os
import shutil
import textwrap

import typer

from ropaca import APP_NAME
from ropaca.library import NotFound, Revoked
from ropaca.matcher import Check, Level, Trials
from ropaca.protocol import Result
from ropaca.recorder import Run
from ropaca.schemas import FileError

# What a command returns to the shell.
WORKED, FAILED, WRONG_USAGE, NOT_COMPATIBLE, HARDWARE, SAFETY, NETWORK, STOPPED = (
    0, 1, 2, 3, 4, 5, 6, 130,
)  # fmt: skip

EXIT_CODES = {
    "collision_risk": SAFETY,
    "hardware_fault": HARDWARE,
    "stopped_by_user": STOPPED,
}

# What to do about each kind of failure.
ADVICE = {
    "object_not_found": "Check the colour and the shape, and that the camera can see it.",
    "out_of_reach": "Stay nearer to the middle of the arm's range, or use a longer arm.",
    "grasp_missed": "Watch where the fingers closed: `{app} replay {id}`.",
    "dropped": "Watch where it slipped: `{app} replay {id}`.",
    "collision_risk": "Make room around the arm, or move the object, and try again.",
    "timeout": "Look at what took so long: `{app} logs {id}`.",
    "hardware_fault": "Look at what happened: `{app} logs {id}`.",
}


def stop(why: str, code: int) -> typer.Exit:
    """Say why the command ends here. Raise what this returns."""
    typer.echo(why, err=True)
    return typer.Exit(code)


def not_there(error: NotFound | FileError) -> typer.Exit:
    """The same for a skill or an arm that can't be used."""
    return stop(str(error), NETWORK if isinstance(error, Revoked) else WRONG_USAGE)


def theirs(start: str, text: str) -> str:
    """What a stranger says, after what `start` says about it. All of it stays in a column of its
    own, so that none of it looks like something that ropaca says."""
    width = shutil.get_terminal_size().columns
    if not text.isascii():
        width //= 2  # some letters are twice as wide as others
    width, text = max(width, len(start) + 20), " ".join(text.split())
    return textwrap.fill(text, width, initial_indent=start, subsequent_indent=" " * len(start))


def paint(text: str, colour: str) -> str:
    """See https://no-color.org. Colours also go when the output isn't a terminal."""
    return text if os.environ.get("NO_COLOR") else typer.style(text, fg=colour)


def table(checks: list[Check]) -> str:
    lines = []
    for check in checks:
        mark = paint("ok", "green") if check.ok else paint("x ", "red")
        lines.append(f"  {mark} {check.name:<9} {check.text}")
    return "\n".join(lines)


def headline(skill: str, arm: str, level: Level) -> str:
    colour = {Level.VERIFIED: "green", Level.NOT_COMPATIBLE: "red"}.get(level, "yellow")
    return f"{skill} on {arm}: {paint(level.upper(), colour)}"


def ending(run: Run, *, told: bool = False, command: str = "") -> str:
    """How a run went, why, and what to do next. If someone was `told` what happened meanwhile, this
    doesn't say it again. Nor does it send anyone to the `command` that they have just used."""
    result = run.result
    if result is None:
        return "It never ended. The computer or the program stopped in the middle of it."
    known = told and any(event.text == result.message for event in run.events)
    lines = [f"{verdict(result)} {'' if known else result.message}".strip()]
    # What kept it from starting says itself what to do.
    if result.success is False and not run.invalid and result.code in ADVICE:
        advice = ADVICE[result.code].format(app=APP_NAME, id=run.id)
        if not (command and f"`{APP_NAME} {command} " in advice):
            lines.append(advice)
    if run.trace:
        lines.append(f"\n{run.trace.strip()}")
    return "\n".join(lines)


# Why a trial that was cut short doesn't count.
STOPPED_EARLY = "The test was stopped."


def verdict(result: Result) -> str:
    if result.success:
        return paint("It worked.", "green")
    if result.success is None:
        return paint("Did it work?", "yellow")
    return paint("It didn't work.", "red")


def exit_code(result: Result | None) -> int:
    if result is None or not result.success:
        return EXIT_CODES.get((result and result.code) or "", FAILED)
    return WORKED


def count(runs: list[Run]) -> str:
    """`18 of 20 (90%, likely 70-97%)`, and how many don't count."""
    valid = [run for run in runs if not run.invalid]
    worked = sum(bool(run.result and run.result.success) for run in valid)
    left_out = len(runs) - len(valid)
    return f"{Trials(worked, len(valid))}" + (f", {left_out} left out" if left_out else "")
