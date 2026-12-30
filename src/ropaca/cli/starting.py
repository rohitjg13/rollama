"""Makes the folder of a new skill, which already runs."""

import ast
import keyword
import re
import shutil
from pathlib import Path

import yaml
from pydantic import TypeAdapter, ValidationError

from ropaca import APP_NAME, library
from ropaca.schemas import LearnedSkill, Skill
from ropaca.schemas.base import Slug
from ropaca.schemas.skill import Param, named

STARTER = Path(__file__).parents[1] / "starter"


def new(name: str, source: str) -> tuple[Path, Skill]:
    """A copy of another skill with a name of its own. Raises ValueError, NotFound or FileError."""
    try:
        TypeAdapter(Slug).validate_python(name)
    except ValidationError:
        raise ValueError(
            f"`{name}` can't be the name of a skill. Use lower-case letters, digits and hyphens, "
            "such as `draw-a-star`."
        ) from None
    folder = Path(name)
    if folder.exists():
        raise ValueError(f"There already is a folder {name} here. Choose another name.")
    if name in library.skills():
        raise ValueError(f"There already is a skill called `{name}`. Choose another name.")

    origin, old = library.skill(source)
    if isinstance(old, LearnedSkill):
        raise ValueError(
            f"{old.name} is a neural network, so it has no code to start from. Choose a program, "
            "such as `pick-cube`."
        )
    code = _renamed((origin / "skill.py").read_text(encoding="utf-8"), name)
    manifest = (origin / "skill.yaml").read_text(encoding="utf-8")
    for key, value in (("name", yaml.safe_dump(name).splitlines()[0]), ("version", "0.1.0")):
        manifest = re.sub(rf"(?m)^{key}:[ \t]*[^\s#]+", f"{key}: {value}", manifest, count=1)

    # Links stay links, so that nobody's skill can bring files along from elsewhere.
    shutil.copytree(
        origin, folder, symlinks=True, ignore=shutil.ignore_patterns(library.IGNORED, ".*")
    )
    for file, text in (
        ("skill.py", code),
        ("skill.yaml", manifest),
        ("README.md", _readme(name, old, "" if origin == STARTER else old.name)),
    ):
        (folder / file).unlink(missing_ok=True)
        (folder / file).write_text(text, encoding="utf-8", newline="\n")  # as in its hash
    return library.skill(f"./{name}")


def _renamed(code: str, name: str) -> str:
    """The same program, whose skill is called like this."""
    word = name.replace("-", "_")
    if not word.isidentifier() or keyword.iskeyword(word):
        word = f"skill_{word}"
    for each in ast.parse(code).body:
        marks = getattr(each, "decorator_list", ())
        if isinstance(each, ast.FunctionDef) and any(
            isinstance(mark, ast.Name) and mark.id == "skill" for mark in marks
        ):
            lines = code.splitlines(keepends=True)
            line = lines[each.lineno - 1]
            lines[each.lineno - 1] = line.replace(f"def {each.name}(", f"def {word}(", 1)
            return "".join(lines)
    return code


def how_to_run(name: str, skill: Skill) -> str:
    return f"{APP_NAME} run ./{name} --sim{needed(skill)}"


def needed(skill: Skill) -> str:
    """The options that a command can't do without, with values that work if they are known."""

    def example(key: str, option: Param) -> str:
        if option.choices:
            return f'"{option.choices[0]}"'
        return '"red cube"' if f"{{{key}}}" in named(skill.success) else "..."

    return "".join(
        f" --{key.replace('_', '-')} {example(key, option)}"
        for key, option in skill.params.items()
        if option.required
    )


def _readme(name: str, skill: Skill, origin: str) -> str:
    """Nothing that was measured for the other skill is true for this one."""
    made = f"It began as a copy of `{origin}` {skill.version}.\n\n" if origin else ""
    return (
        f"# {name}\n\n{skill.description}.\n\n    {how_to_run(name, skill)}\n\n{made}"
        "**Tested:** not yet, neither in simulation nor on hardware.\n"
    )
