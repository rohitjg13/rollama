"""Copies the description of an arm, for others who have built the same one.

A profile and its model describe a type of arm. The port, the servos' zero points and the cameras of
one arm are in other files, which never leave this computer.
"""

import re
import shutil
from pathlib import Path

import yaml

from ropaca.robot import Robot

TERMS = ("LICENSE*", "NOTICE*")


def copy(robot: Robot, to: Path, author: str | None = None) -> list[str]:
    """Make the folder `to` with everything that the arm needs, and nothing else that happens to lie
    next to it. Returns the files' names. Raises OSError, ValueError or FileError."""
    here = robot.file.parent.resolve()
    terms = [file for pattern in TERMS for file in here.glob(pattern)]
    files = sorted({file.resolve() for file in (robot.file, *robot.files, *terms)})
    for file in files:
        if not file.is_relative_to(here):
            raise ValueError(f"The arm's model uses {file}. Move that into {here} first.")
    to.mkdir(parents=True)
    try:
        for file in files:
            copied = to / file.relative_to(here)
            copied.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(file, copied)
        profile = to / robot.file.name
        if author:
            line = yaml.safe_dump({"author": author}, allow_unicode=True).strip()
            text = profile.read_text(encoding="utf-8")
            text = re.sub(r"(?m)^author:.*$", lambda _: line, text, count=1)
            profile.write_text(text, encoding="utf-8")
        Robot.load(profile)
    except BaseException:
        shutil.rmtree(to)
        raise
    return [file.relative_to(here).as_posix() for file in files]
