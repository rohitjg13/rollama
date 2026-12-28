"""Show the scenes of a robot skill, agree to them, and test the finished skill in new ones."""

import itertools
import random
import threading
from pathlib import Path

import numpy as np
import typer

from ropaca import APP_NAME, approval, checks, library, recorder
from ropaca.cli import words
from ropaca.cli.trials import where
from ropaca.objects import Thing, UnknownThing
from ropaca.perception import pictures
from ropaca.protocol import Refused
from ropaca.recorder import Final, Run
from ropaca.robot import Robot
from ropaca.runtime import run as runtime
from ropaca.runtime.run import Params
from ropaca.runtime.worker import WorkerFailed
from ropaca.schemas import Skill
from ropaca.schemas.skill import Area, Completed, LinesDrawn, ObjectInArea
from ropaca.sim import Simulation
from ropaca.types import Array

# How many trials a final test has at least, and how many final tests someone may do for what was
# agreed to. With more, one of them would sooner or later look good by chance.
FINAL, MOST = 100, 3

SEEDS = range(4)  # of the scenes in the picture


def show(
    name: str, folder: Path, skill: Skill, params: Params, robot: Robot, out: Path, *, approve: bool
) -> None:
    """Make a picture of four scenes, and say what has to be so in the end."""
    try:
        meaning = checks.meaning(skill.success, params)
        scenes = runtime.lay_out(robot, folder, skill, params, SEEDS, threading.Event())
    except (Refused, WorkerFailed, UnknownThing) as error:
        raise words.stop(str(error), words.WRONG_USAGE) from None
    areas: dict[Thing, Area] = {}
    lines: list[Array] = []
    if isinstance(skill.success, LinesDrawn):
        _, lines = checks.lines(skill.success, params)
    if isinstance(skill.success, ObjectInArea):
        areas = {checks.meant(what, params): area for what, area in skill.success.areas.items()}
    images = []
    try:
        for seed, objects in zip(SEEDS, scenes, strict=True):
            simulation = Simulation(robot, objects, seed=seed)
            simulation.connect()
            images.append(simulation.picture(640, 480, areas, lines))
            simulation.disconnect()
        out.write_bytes(pictures.png(np.vstack([np.hstack(images[:2]), np.hstack(images[2:])])))
    except OSError as error:
        raise words.stop(f"The picture can't be made. {error}", words.WRONG_USAGE) from None

    typer.echo(f"{out} shows four scenes of {skill.name}. Each trial gets another one.")
    typer.echo("In the first of them:")
    for thing in scenes[0]:
        typer.echo(f"  The {thing.name} is {where(thing)}.")
    if not scenes[0]:
        typer.echo("  The table is empty.")
    typer.echo(f"\nA run counts as a success if {meaning}.")
    if isinstance(skill.success, Completed):
        typer.echo("So a test can't tell whether it did what you want.")
    if approve:
        approval.approve(folder, skill, params)
        typer.echo("\nYou agreed to this. From now on, change only skill.py.")
    elif approval.mark(folder, skill, params) in _marks(folder):
        typer.echo("\nYou have agreed to this before.")
    else:
        typer.echo("\nIf that is what you want, run the same command again with --approve.")


def warn(folder: Path, skill: Skill) -> str:
    """What to say if a test isn't the one that someone agreed to."""
    if all(approval.holds(each, folder, skill) for each in approval.of(folder)):
        return ""
    return (
        "The scenes or the check have changed since you agreed to them. Look at them again with\n"
        f"`{APP_NAME} skill scene`."
    )


def begin(folder: Path, skill: Skill, params: Params, arm: str, trials: int) -> tuple[Final, int]:
    """What a final test is a test of, and its first seed. Stops if there can't be one."""
    if trials < FINAL:
        raise words.stop(f"A final test has at least {FINAL} trials.", words.WRONG_USAGE)
    mark = approval.mark(folder, skill, params)
    if mark not in _marks(folder):
        why = "Nobody has agreed to its scenes and its check yet."
        if any(each.params == params for each in approval.of(folder)):
            why = "Its scenes or its check aren't the ones that you agreed to."
        elif approval.of(folder):
            why = "Nobody has agreed to its scenes and its check with these options yet."
        raise words.stop(f"{why} `{APP_NAME} skill scene` shows them.", words.WRONG_USAGE)
    before = list(recorder.newest())
    same = {
        run.test for run in before if run.arm == arm and run.final and run.final.approval == mark
    }
    if len(same) >= MOST:
        raise words.stop(
            f"There have been {MOST} final tests on this arm, and more would only wait for a lucky "
            f"one.\n\n{all_of_them(folder, skill, before)}",
            words.WRONG_USAGE,
        )
    used = {run.seed for run in before if run.skill == skill.name}
    while True:
        first = random.SystemRandom().randrange(10**9)
        if used.isdisjoint(range(first, first + trials)):
            return Final(approval=mark, trials=trials), first


def all_of_them(folder: Path, skill: Skill, runs: list[Run]) -> str:
    """Every final test, also the bad ones and those that were stopped. The oldest comes first."""
    finals = [run for run in runs if run.final and run.skill == skill.name]
    known, now = _marks(folder), library.fingerprint(folder)
    lines = [f"All final tests of {skill.name}, in simulation:"]
    for _, group in itertools.groupby(reversed(finals), key=lambda run: run.test):
        trials = list(group)
        first = trials[0]
        assert first.final  # noqa: S101
        options = "".join(f", {key} {value}" for key, value in first.params.items())
        when = f"{first.started.astimezone():%d %b %H:%M}"
        line = f"  {when}  {first.arm_name}{options}: {words.count(trials)}"
        if len(trials) < first.final.trials or any(
            run.invalid == words.STOPPED_EARLY for run in trials
        ):
            line += f", stopped before all {first.final.trials} trials were done"
        if first.final.approval not in known:
            line += ", with other scenes or another check"
        elif first.skill_hash != now:
            line += ", before its files were changed"
        lines.append(line)
    return "\n".join(lines)


def _marks(folder: Path) -> set[str]:
    return {each.mark for each in approval.of(folder)}
