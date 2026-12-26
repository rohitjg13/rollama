"""Finds skills and arms by name, or by the path of a folder."""

import difflib
import hashlib
from pathlib import Path

from rollama import folders
from rollama.robot import Robot
from rollama.schemas import Skill, load_skill

# Files that Python makes by itself. They say nothing about what a skill does.
IGNORED = "__pycache__"


class NotFound(Exception):
    """There is nothing with that name. The message says what there is instead."""


def skills() -> list[str]:
    return _names("skills", "skill.yaml")


def skill(name: str) -> tuple[Path, Skill]:
    """A skill's folder and its manifest. Raises NotFound or FileError."""
    file = _find("skills", "skill", name, "skill.yaml")
    return file.parent, load_skill(file)


def arm(name: str) -> Robot:
    """Raises NotFound or FileError."""
    return Robot.load(_find("profiles", "arm", name, "profile.yaml"))


def fingerprint(folder: Path) -> str:
    """The same for the same files, wherever they are. Any change to a file changes it."""
    total = hashlib.sha256()
    files = (path for path in folder.rglob("*") if path.is_file() and IGNORED not in path.parts)
    for path in sorted(files):
        content = hashlib.sha256(path.read_bytes()).hexdigest()
        total.update(f"{content} {path.relative_to(folder).as_posix()}\n".encode())
    return total.hexdigest()


def _names(kind: str, file: str) -> list[str]:
    return sorted(path.parent.name for path in folders.built_in(kind).glob(f"*/{file}"))


def _find(kind: str, what: str, name: str, file: str) -> Path:
    # A name never means a folder that happens to be here, so nothing can be run by accident.
    if "/" in name or "\\" in name or name in (".", ".."):
        path = Path(name).expanduser().resolve()
        path = path if path.name == file else path / file
        if path.is_file():
            return path
        raise NotFound(f"There is no {file} in {path.parent}.")
    names = _names(kind, file)
    if name in names:
        return folders.built_in(kind) / name / file
    if (Path(name) / file).is_file():
        raise NotFound(f"To use the folder that is here, write `./{name}`.")
    if close := difflib.get_close_matches(name, names, 1):
        hint = f"Did you mean `{close[0]}`?"
    elif names:
        hint = f"There is: {', '.join(names)}."
    else:
        hint = "None comes with rollama yet, so give the path of its folder."
    raise NotFound(f"There is no {what} called `{name}`. {hint}")
