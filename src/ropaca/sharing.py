"""Copies the description of an arm, for others who have built the same one.

A profile and its model describe a type of arm. The port, the servos' zero points and the cameras of
one arm are in other files, which never leave this computer.
"""

import re
import shutil
from pathlib import Path

import yaml

from ropaca import library
from ropaca.robot import Robot
from ropaca.schemas import FileError, load_profile
from ropaca.schemas.registry import Results

PROFILE = "profile.yaml"
TERMS = ("LICENSE*", "NOTICE*")

# Of an arm that someone sends with their results.
# ponytail: everyone who copies our repository gets these files. If that becomes too much, let
# people keep them in a repository of their own, as for robot skills.
MOST = 5_000_000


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


def what_is_wrong(folder: Path, sent: Results) -> str | None:
    """With the arm in `folder`, which came with these results. This only reads the profile, because
    MuJoCo shouldn't get a stranger's model where nobody asked for it."""
    files = [file for file in folder.rglob("*") if file.is_file()]
    if sum(file.stat().st_size for file in files) > MOST:
        return f"The arm's files take more than {MOST / 1e6:.0f} MB together."
    try:
        profile = load_profile(folder / PROFILE)
    except FileError as error:
        return str(error)
    arm, version = sent.arm.rpartition("/")[2], sent.tests[0].profile_version
    if (profile.model, profile.profile_version) != (arm, version):
        return f"The profile is about {profile.model} {profile.profile_version}."
    terms = [file.name for pattern in TERMS for file in folder.glob(pattern)]
    if library.fingerprint(folder, without=terms) != sent.tests[0].profile_hash:
        return "The tests were with another profile or model than the one that is there."
    return None
