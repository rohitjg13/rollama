"""Asks before a learned skill's large downloads. Nothing moves here."""

import sys
from pathlib import Path

import typer

from ropaca import APP_NAME, learned
from ropaca.cli import keys, words
from ropaca.runtime.worker import WorkerFailed
from ropaca.schemas import LearnedSkill, Skill


def get(folder: Path, skill: Skill, *, yes: bool) -> None:
    """All that this skill needs to run, unless it is here already."""
    if not isinstance(skill, LearnedSkill):
        return
    where = skill.model.weights
    try:
        if not learned.installed():
            _ask(
                f"\n{skill.name} is a neural network. To run it, {APP_NAME} needs LeRobot and "
                "PyTorch, once, in a folder\nof their own. That is a download of about "
                f"{learned.size()}, and takes several times as much space on the disk.",
                yes,
            )
            learned.install()
        try:
            learned.weights(folder, where)
        except WorkerFailed as error:
            if where.startswith("./"):
                raise words.stop(str(error), words.WRONG_USAGE) from None
            megabytes = learned.weights_size(where) / 1e6
            _ask(
                f"\nThe model itself comes from {where.partition('@')[0]} on Hugging Face. That is "
                f"a download of {megabytes:.0f} MB.",
                yes,
            )
            learned.fetch(where)
    except OSError as error:
        raise words.stop(str(error), words.NETWORK) from None


def for_training(*, yes: bool) -> None:
    """All that LeRobot needs to record and to train, unless it is here already."""
    if learned.installed(training=True):
        return
    again = learned.too_new()
    if again and sys.version_info >= (3, 14):
        raise words.stop(
            "On Linux, LeRobot can't record or train with Python 3.14 yet. With an older Python it "
            f"can:\n\n  uv tool install --python 3.13 {APP_NAME}",
            words.NOT_COMPATIBLE,
        )
    missing = again or not learned.installed()
    first = f"{learned.size()} for LeRobot and PyTorch, and " if missing else ""
    try:
        _ask(
            "\nLeRobot records and trains. It needs more for that, once, in a folder of its own. "
            f"That is a download\nof about {first}{learned.MORE} for what it needs besides, and "
            "takes several times as much space on the disk.",
            yes,
        )
        if missing:
            learned.install()
        learned.install_training()
    except OSError as error:
        raise words.stop(str(error), words.NETWORK) from None


def _ask(what: str, yes: bool) -> None:
    if sys.platform == "win32":  # `lend` makes links, and most people may not do that there
        raise words.stop(
            f"{APP_NAME} can't run or train neural networks on Windows yet. That needs Linux or a "
            "Mac.",
            words.NOT_COMPATIBLE,
        )
    typer.echo(what, err=True)
    if yes:
        return
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        raise words.stop("Add --yes to agree to that.", words.WRONG_USAGE)
    if keys.ask("Go on? [y/N]").strip().lower()[:1] != "y":
        raise words.stop("Nothing was downloaded.", words.STOPPED)
