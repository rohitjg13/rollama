"""Finds skills and arms by name, or by the path of a folder."""

import ast
import difflib
import hashlib
from collections.abc import Collection
from pathlib import Path

from ropaca import folders
from ropaca.robot import Robot
from ropaca.schemas import FileError, Skill, load_skill
from ropaca.schemas.files import Problem

# Files that Python makes by itself. They say nothing about what a skill does.
IGNORED = "__pycache__"

# These say something about a skill and aren't part of what it does. So whoever adds the results of
# a test to them hasn't changed what was tested.
ABOUT = ("README.md", "LICENSE", "clip.png")


class NotFound(Exception):
    """There is nothing with that name. The message says what there is instead."""


def skills() -> list[str]:
    return _names("skills", "skill.yaml")


def skill(name: str) -> tuple[Path, Skill]:
    """A skill's folder and its manifest. Raises NotFound or FileError."""
    file = _find("skills", "skill", name, "skill.yaml")
    manifest = load_skill(file)
    for code in ("skill.py" if manifest.kind == "coded" else None, manifest.simulation.scene):
        if code:
            _is_python(file.parent / code)
    return file.parent, manifest


def arms() -> list[str]:
    return _names("profiles", "profile.yaml")


def own_arms() -> Path:
    """The folder with the arms that someone has built and set up on this computer."""
    return folders.data() / "arms"


def arm(name: str) -> Robot:
    """Raises NotFound or FileError."""
    return Robot.load(_find("profiles", "arm", name, "profile.yaml"))


def arm_name(said: str) -> str:
    """What to call an arm from now on. `SO-101` is `so101`, and a folder is found from anywhere."""
    if _is_path(said):
        path = Path(said).expanduser().resolve()
        return str(path.parent if path.name == "profile.yaml" else path)
    short = "".join(filter(str.isalnum, said.lower()))
    return short if short in arms() else said


def fingerprint(folder: Path, without: Collection[str] = ABOUT) -> str:
    """The same for the same files, wherever they are. Any change to a file changes it, except to
    those that you leave out."""
    total = hashlib.sha256()
    files = (path for path in folder.rglob("*") if path.is_file() and IGNORED not in path.parts)
    for path in sorted(files):
        name = path.relative_to(folder).as_posix()
        if name not in without:
            content = hashlib.sha256(path.read_bytes()).hexdigest()
            total.update(f"{content} {name}\n".encode())
    return total.hexdigest()


def _is_python(file: Path) -> None:
    """Raises FileError if this can't be a program. It is only read, never run."""
    try:
        ast.parse(file.read_bytes())
    except OSError:
        problem = Problem(file, 1, "", "The skill needs this file.", "Add it, or change its name.")
    except (SyntaxError, ValueError) as error:
        line, what = 1, str(error)
        if isinstance(error, SyntaxError):
            line, what = error.lineno or 1, error.msg
        problem = Problem(file, line, "", f"{what}.", "Correct this. Python can't read the file.")
    else:
        return
    raise FileError(problem)


def _names(kind: str, file: str) -> list[str]:
    return sorted(path.parent.name for place in _places(kind) for path in place.glob(f"*/{file}"))


def _places(kind: str) -> list[Path]:
    built_in = folders.built_in(kind)
    return [built_in, own_arms()] if kind == "profiles" else [built_in]


def _is_path(name: str) -> bool:
    """A name never means a folder that happens to be here, so nothing can be run by accident."""
    return "/" in name or "\\" in name or name in (".", "..")


def _find(kind: str, what: str, name: str, file: str) -> Path:
    if _is_path(name):
        path = Path(name).expanduser().resolve()
        path = path if path.name == file else path / file
        if path.is_file():
            return path
        if not path.parent.is_dir():
            raise NotFound(f"There is no folder {path.parent}.")
        raise NotFound(f"There is no {file} in {path.parent}.")
    names = _names(kind, file)
    if name in names:
        files = (place / name / file for place in _places(kind))
        return next(path for path in files if path.is_file())
    if (Path(name) / file).is_file():
        raise NotFound(f"To use the folder that is here, write `./{name}`.")
    if close := difflib.get_close_matches(name, names, 1):
        hint = f"Did you mean `{close[0]}`?"
    else:
        hint = f"There is: {', '.join(names)}. For your own, give the path of its folder."
    raise NotFound(f"There is no {what} called `{name}`. {hint}")
