"""What a skill has to be like before others can get it. The same rules hold on its author's
computer, before anything is uploaded, and in the checks on a pull request.

Nothing of the skill is run or imported here.
"""

import ast
import os
import re
import subprocess
import sys
from collections.abc import Iterator, Mapping
from pathlib import Path

from packaging.licenses import InvalidLicenseExpression, canonicalize_license_expression

from ropaca import APP_NAME, installing, library
from ropaca.schemas import FileError, LearnedSkill, Skill
from ropaca.schemas.files import Problem
from ropaca.schemas.registry import MAX_BYTES

LICENSES = ("LICENSE", "LICENSE.md", "LICENSE.txt", "COPYING")

# What every ropaca brings along. It doesn't install packages for a skill, so with any other one
# the skill would only run on its author's computer.
THERE = {*sys.stdlib_module_names, APP_NAME, "numpy"}
LISTS = {
    "uv.lock", "poetry.lock", "pdm.lock", "pylock.toml", "Pipfile", "Pipfile.lock",
    "requirements.txt", "pyproject.toml", "setup.py", "environment.yml",
}  # fmt: skip

# The shapes of passwords and keys. The message never repeats one.
SECRETS = {
    "a private key": rb"-----BEGIN [A-Z ]*PRIVATE KEY",
    "a GitHub token": rb"\b(gh[pousr]_[A-Za-z0-9]{36}|github_pat_[A-Za-z0-9_]{50})",
    "a Hugging Face token": rb"\bhf_[A-Za-z0-9]{30}",
    "a key for Amazon's cloud": rb"\b(AKIA|ASIA)[0-9A-Z]{16}\b",
    "a key for Google's cloud": rb"\bAIza[0-9A-Za-z_-]{35}",
    "a key for a service": rb"\b(sk-[A-Za-z0-9_-]{32}|xox[abprs]-[0-9A-Za-z-]{20}|pypi-[\w-]{50})",
    "a password": rb"(?i)\b(password|passwd|secret|((access|auth|api)[_-]?)?token"
    rb"|(api|access|secret|private)[_-]?key)[\"']?\s*[:=]\s*[\"'][^\"'\s]{8,}[\"']",
}
SECRET_FILES = re.compile(
    r"(?i)(\.env(\..*)?|\.netrc|\.pypirc|\.npmrc|id_(rsa|dsa|ecdsa|ed25519)|credentials(\.json)?"
    r"|.*\.(pem|p12|pfx|key|keystore))"
)

# `/home/you` and the like are examples, and say nothing about anyone.
HOMES = re.compile(
    rb"(?<![\w.])(?:(?:/mnt/[a-z])?/Users/|/home/|[A-Za-z]:(?:\\\\?|/)Users(?:\\\\?|/))"
    rb"(?!(?:you|user|username|name|me|Shared)\b)\w[\w.-]*"
)


# Git's variables that name a repository. Someone may have set them for another one.
ELSEWHERE = {
    "GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR", "GIT_OBJECT_DIRECTORY",
    "GIT_NAMESPACE", "GIT_PREFIX",
}  # fmt: skip


def for_git() -> dict[str, str]:
    """The environment for Git, which then only touches the folder where it is started."""
    return {name: value for name, value in os.environ.items() if name not in ELSEWHERE}


def files_in(folder: Path, without: Path | None = None) -> dict[str, bytes]:
    """All that others would get, by its path. Raises FileError if that can't be shared."""
    paths = [path for path in _paths(folder) if not (without and path.is_relative_to(without))]
    problems = []
    for path in paths:
        if path.is_symlink() or not path.is_file():
            why = "This is a link, or something else that isn't a file."
            problems.append(Problem(path, 1, "", why, "Put the file itself there."))
    if len({parent for path in paths for parent in path.parents} | set(paths)) > (
        installing.MAX_FILES
    ):
        why = f"It has more than {installing.MAX_FILES} files and folders."
        problems.append(Problem(folder, 1, "", why, "Take away what isn't part of the skill."))
    elif not problems and sum(path.stat().st_size for path in paths) > MAX_BYTES:
        why = f"All files together are larger than {MAX_BYTES // 1_000_000} MB."
        problems.append(Problem(folder, 1, "", why, "Take away what isn't part of the skill."))
    if problems:
        raise FileError(*problems)
    return {path.relative_to(folder).as_posix(): path.read_bytes() for path in sorted(paths)}


def check(folder: Path, files: Mapping[str, bytes]) -> Skill:
    """`files` are those in the folder. Raises FileError with all that is wrong."""
    _, skill = library.read(folder / "skill.yaml")
    problems = [
        *_names(folder, files),
        *_papers(folder, files, skill),
        *_packages(folder, files, skill),
        *private(folder, files),
    ]
    if problems:
        raise FileError(*problems)
    return skill


def weights_in(folder: Path, skill: Skill) -> Path | None:
    """The folder with the model, if it is in the skill's own."""
    if isinstance(skill, LearnedSkill) and skill.model.weights.startswith("./"):
        return folder / skill.model.weights
    return None


def check_weights(folder: Path) -> list[Path]:
    """The files of a model, before they go to Hugging Face. Raises FileError."""
    found = [path for path in _paths(folder) if path.is_file()]
    problems = [
        Problem(
            path, 1, "", f"This isn't part of a model that {APP_NAME} can load.", "Take it away."
        )
        for path in found
        if path.is_symlink() or path.suffix not in (".json", ".safetensors")
    ]
    if not any(path.suffix == ".safetensors" for path in found):
        why = "There are no weights in the format safetensors."
        problems.append(Problem(folder, 1, "", why, "Put them there. No other format is allowed."))
    texts = {
        path.relative_to(folder).as_posix(): path.read_bytes()
        for path in found
        if path.suffix == ".json"
    }
    problems += private(folder, texts)
    if problems:
        raise FileError(*problems)
    return sorted(found)


def _paths(folder: Path) -> list[Path]:
    if (folder / ".git").exists():
        # Not what its author has told Git to ignore. A folder can name a program for `fsmonitor`.
        command = ["git", "-c", "core.fsmonitor=false", "ls-files", "-z", "-co"]
        try:
            listed = subprocess.run(  # noqa: S603
                [*command, "--exclude-standard"],
                cwd=folder,
                env=for_git(),
                capture_output=True,
                check=True,
            ).stdout.decode()
        except (OSError, subprocess.CalledProcessError) as error:
            why = f"Git can't say which files belong to it. {error}"
            raise FileError(Problem(folder, 1, "", why, "Try `git status` there.")) from None
        paths = [folder / name for name in dict.fromkeys(listed.split("\0")) if name]
        paths = [path for path in paths if path.is_symlink() or path.exists()]
    else:
        paths = [path for path in folder.rglob("*") if path.is_symlink() or not path.is_dir()]
    # The first Python makes by itself, and the second macOS.
    return [p for p in paths if library.IGNORED not in p.parts and p.name != ".DS_Store"]


def _names(folder: Path, files: Mapping[str, bytes]) -> Iterator[Problem]:
    seen: set[str] = set()
    for name in files:
        if why := installing.wrong_name(name):
            fix = "Take it away, or call it something with plain letters, digits, `-`, `_` and `.`."
            yield Problem(folder / name, 1, "", f"This is a file {why}.", fix)
        if name.lower() in seen:
            why = "Another file has the same name, except for capital letters."
            yield Problem(
                folder / name, 1, "", why, "Rename one. Some disks can't tell them apart."
            )
        seen.add(name.lower())


def _papers(folder: Path, files: Mapping[str, bytes], skill: Skill) -> Iterator[Problem]:
    try:
        clear = "LicenseRef-" not in canonicalize_license_expression(skill.license)
    except InvalidLicenseExpression:
        clear = False
    if not clear:
        yield Problem(
            folder / "skill.yaml",
            1,
            "license",
            f"`{skill.license}` isn't the name of a known license.",
            "Use one from https://spdx.org/licenses, such as `Apache-2.0`.",
        )
    if not any(files.get(name, b"").strip() for name in LICENSES):
        fix = f"Put the whole text of {skill.license} there. https://spdx.org/licenses has it."
        why = "There is no license, so nobody would be allowed to use the skill."
        yield Problem(folder / "LICENSE", 1, "", why, fix)
    if not files.get("README.md", b"").strip():
        why = "There is no README."
        fix = "Say what the skill does, what it needs, and what you have tested."
        yield Problem(folder / "README.md", 1, "", why, fix)


def _packages(folder: Path, files: Mapping[str, bytes], skill: Skill) -> Iterator[Problem]:
    """Whatever the skill's code imports has to be there on every computer."""
    for name in files:
        if name in LISTS:
            why = f"{APP_NAME} doesn't install packages for a skill, so this would do nothing."
            yield Problem(folder / name, 1, "", why, "Take it away, and use only Python and NumPy.")
    waiting = [name for name in ("skill.py", skill.simulation.scene) if name and name in files]
    seen: set[str] = set()
    while waiting:
        name = waiting.pop()
        if name in seen:
            continue
        seen.add(name)
        try:
            tree = ast.parse(files[name])
        except (SyntaxError, ValueError, RecursionError, MemoryError):
            yield Problem(folder / name, 1, "", "Python can't read this file.", "Correct it.")
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                wanted = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and not node.level:
                wanted = [node.module or ""]
            else:
                continue
            for each in wanted:
                path = each.replace(".", "/")
                own = [n for n in (f"{path}.py", f"{path}/__init__.py") if n in files]
                waiting += own
                package = each.partition(".")[0]
                if not own and package not in THERE and not (folder / package).is_dir():
                    why = f"`{package}` isn't there on other people's computers."
                    fix = "Do it without that. A skill can use Python, NumPy and its own files."
                    yield Problem(folder / name, node.lineno, "", why, fix)


def private(folder: Path, files: Mapping[str, bytes]) -> Iterator[Problem]:
    """What nobody should see: passwords, keys, and paths that say who someone is."""
    home = str(Path.home()).encode()
    for name, content in files.items():
        file = folder / name
        if SECRET_FILES.fullmatch(file.name):
            yield Problem(file, 1, "", "Files like this hold passwords or keys.", "Take it away.")
        for what, shape in SECRETS.items():
            if found := re.search(shape, content):
                why = f"This looks like {what}."
                fix = "Take it out. If it was ever online, make a new one, as others may have it."
                yield Problem(file, _line(content, found.start()), "", why, fix)
        at = found.start() if (found := HOMES.search(content)) else -1
        if at < 0 and len(home) > 5:
            at = content.find(home)
        if at >= 0:
            why = "This is the path of someone's own folder, and it has their name in it."
            fix = "Write a path that begins in the skill's folder."
            yield Problem(file, _line(content, at), "", why, fix)


def _line(content: bytes, at: int) -> int:
    return content.count(b"\n", 0, at) + 1
