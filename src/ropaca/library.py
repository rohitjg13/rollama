"""Finds skills and arms by name, or by the path of a folder."""

import ast
import contextlib
import difflib
import hashlib
import re
from collections.abc import Collection, Iterator, Mapping
from pathlib import Path

from pydantic import ValidationError

from ropaca import APP_NAME, folders, registry
from ropaca.robot import Robot
from ropaca.schemas import FileError, Skill, load_skill
from ropaca.schemas.files import Problem
from ropaca.schemas.registry import SHARED_NAME, Published

# Files that Python makes by itself. They say nothing about what a skill does.
IGNORED = "__pycache__"

# These say something about a skill and aren't part of what it does. So whoever adds the results of
# a test to them hasn't changed what was tested.
ABOUT = ("README.md", "LICENSE", "clip.png")


class NotFound(Exception):
    """There is nothing with that name. The message says what there is instead."""


class NotInstalled(NotFound):
    """The name is one that a shared skill can have."""


class Revoked(NotFound):
    """This version does harm, so nobody gets it any more."""


def skills() -> list[str]:
    """Those that come with ropaca, and then the installed ones, whose names have an author."""
    return built_in_skills() + sorted(
        f"{file.parent.name}/{file.stem}" for file in _receipts().glob("*/*.json")
    )


def usable_skills() -> list[str]:
    """Without those that are broken or revoked."""

    def works(name: str) -> bool:
        with contextlib.suppress(NotFound, FileError):
            return bool(skill(name))
        return False

    return [name for name in skills() if works(name)]


def built_in_skills() -> list[str]:
    return _names("skills", "skill.yaml")


def skill(name: str) -> tuple[Path, Skill]:
    """A skill's folder and its manifest. Raises NotFound or FileError."""
    if is_shared(name):
        return _installed(name)
    file = _find("skills", "skill", name, "skill.yaml")
    if is_by_others(file):  # nobody would hear that it was revoked
        raise NotFound(
            f"This is the folder of an installed skill. Use its name, as in `{APP_NAME} list`."
        )
    return read(file)


def read(file: Path) -> tuple[Path, Skill]:
    """The same for the manifest in any folder. Nothing in it is run."""
    manifest = load_skill(file)
    for code in ("skill.py" if manifest.kind == "coded" else None, manifest.simulation.scene):
        if code:
            _is_python(file.parent / code)
    return file.parent, manifest


def is_shared(name: str) -> bool:
    """`priya/fold-towel` never means a folder that is here. That one is `./priya/fold-towel`."""
    return re.fullmatch(SHARED_NAME, name) is not None


def entry(name: str) -> Published:
    """What the index said about an installed skill when it was installed. Raises NotFound."""
    try:
        return Published.model_validate_json(receipt(name).read_bytes())
    except FileNotFoundError:
        if (Path(name) / "skill.yaml").is_file():
            raise NotFound(f"To use the folder that is here, write `./{name}`.") from None
        close = difflib.get_close_matches(name, skills(), 1)
        hint = f"Did you mean `{close[0]}`?" if close else f"`{APP_NAME} pull {name}` does that."
        raise NotInstalled(f"`{name}` isn't installed. {hint}") from None
    except ValidationError:
        raise NotFound(_damaged(name)) from None


def entries() -> Iterator[Published]:
    """Of all installed skills, except those that can't be read."""
    for name in skills():
        if is_shared(name):
            with contextlib.suppress(NotFound):
                yield entry(name)


def receipt(name: str) -> Path:
    """The file that says that a shared skill is installed, and which version. `name` has to be one
    that `is_shared`."""
    return _receipts() / f"{name}.json"


def files_of(entry: Published) -> Path:
    """Named after what is in it, so that a folder never changes into another version."""
    return _all_files() / entry.sha256


def is_whole(entry: Published) -> bool:
    """Whether its files are exactly those that someone agreed to."""
    return fingerprint(files_of(entry), without=()) == entry.sha256


def _installed(name: str) -> tuple[Path, Skill]:
    known = entry(name)
    if why := registry.why_revoked(known):
        raise Revoked(
            f"{name} {known.version} was revoked, and {APP_NAME} doesn't run it any more: {why}\n"
            f"`{APP_NAME} update {name}` looks for another version, and `{APP_NAME} rm {name}` "
            "removes it."
        )
    if not is_whole(known):
        raise NotFound(_damaged(name))
    folder, manifest = read(files_of(known) / "skill.yaml")
    # With its author, or else its runs would count for another skill that calls itself the same.
    return folder, manifest.model_copy(update={"name": name})


def _damaged(name: str) -> str:
    return (
        f"The files of {name} aren't those that were installed. `{APP_NAME} pull {name}` gets them "
        f"again. To change a skill, make a copy: `{APP_NAME} skill new my-skill --from ...`."
    )


def is_by_others(folder: Path) -> bool:
    """Whether these are the files of an installed skill."""
    return folder.resolve().is_relative_to(_all_files().resolve())


def _all_files() -> Path:
    return folders.data() / "skill-files"


def _receipts() -> Path:
    return folders.data() / "skills"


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
    if is_path(said):
        path = Path(said).expanduser().resolve()
        return str(path.parent if path.name == "profile.yaml" else path)
    short = "".join(filter(str.isalnum, said.lower()))
    return short if short in arms() else said


def fingerprint(folder: Path, without: Collection[str] = ABOUT) -> str:
    """The same for the same files, wherever they are. Any change to a file changes it, except to
    those that you leave out."""
    files = {
        path.relative_to(folder).as_posix(): path
        for path in folder.rglob("*")
        if path.is_file() and IGNORED not in path.parts
    }
    return combined(
        {
            name: hashlib.sha256(path.read_bytes()).hexdigest()
            for name, path in files.items()
            if name not in without
        }
    )


def arm_fingerprint(robot: Robot) -> str:
    """The same for the same profile and model, wherever they are. Two arms can have one name and be
    different, so this says which one a run was about."""
    here = robot.file.parent.resolve()
    hashes = {}
    for file in {each.resolve() for each in (robot.file, *robot.files)}:
        name = file.relative_to(here) if file.is_relative_to(here) else file
        hashes[name.as_posix()] = hashlib.sha256(file.read_bytes()).hexdigest()
    return combined(hashes)


def combined(hashes: Mapping[str, str]) -> str:
    """One hash for many files, from the SHA-256 of each. The index has these, so this can't change
    any more."""
    total = hashlib.sha256()
    for name in sorted(hashes, key=lambda name: name.split("/")):
        total.update(f"{hashes[name]} {name}\n".encode())
    return total.hexdigest()


def _is_python(file: Path) -> None:
    """Raises FileError if this can't be a program. It is only read, never run."""
    try:
        ast.parse(file.read_bytes())
    except OSError:
        problem = Problem(file, 1, "", "The skill needs this file.", "Add it, or change its name.")
    except (SyntaxError, ValueError, RecursionError, MemoryError) as error:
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


def is_path(name: str) -> bool:
    """A name never means a folder that happens to be here, so nothing can be run by accident."""
    return "/" in name or "\\" in name or name in (".", "..")


def _find(kind: str, what: str, name: str, file: str) -> Path:
    if is_path(name):
        path = Path(name).expanduser().resolve()
        path = path if path.name == file else path / file
        if path.is_file():
            return path
        if path.parent.is_file():
            raise NotFound(f"{path.parent} is a file. Give the folder that it is in.")
        if not path.parent.is_dir():
            raise NotFound(f"There is no folder {path.parent}.")
        raise NotFound(f"There is no {file} in {path.parent}. Is it another folder?")
    names = skills() if kind == "skills" else _names(kind, file)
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
