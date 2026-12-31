"""Puts a skill online, and asks for a place in the public list.

GitHub's own program `gh` does it, and Hugging Face's `hf`, as whoever is signed in there. ropaca
never sees their tokens. What is there already is left as it is, so all of this can be done again
after it was cut short.
"""

import glob
import hashlib
import http
import json
import re
import shutil
import subprocess
import time
import urllib.error
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from ropaca import APP_NAME, installing, library, registry, sharing, vetting
from ropaca.robot import Robot
from ropaca.schemas import Skill
from ropaca.schemas.registry import Entry, Index, Results, load_entry, load_results

UPSTREAM = f"rohitjg13/{APP_NAME}"
HARM = f"https://github.com/{UPSTREAM}/blob/main/SAFETY.md#report-a-harmful-robot-skill"
HUB = "https://huggingface.co"

# GitHub needs a moment before something new is there for everybody.
TRIES, PAUSE = 5, 3.0

# Only for the time before the real commit is known.
UNKNOWN = "0" * 40


class Failed(Exception):
    """It didn't work. The message says why."""


@dataclass(frozen=True)
class Account:
    login: str
    id: int

    @property
    def author(self) -> str:
        return self.login.lower()

    @property
    def address(self) -> str:
        """GitHub gives everyone this one, so that nobody has to show their own."""
        return f"{self.id}+{self.login}@users.noreply.github.com"


def account() -> Account:
    """Who is signed in on GitHub."""
    me = _github("GET", "user")
    return Account(me["login"], me["id"])


def get_list(place: Path) -> Index:
    """A copy of the list as it is now, in a new folder. Raises Failed or FileError."""
    address = f"https://github.com/{UPSTREAM}.git"
    # All commits, because someone's own copy on GitHub may be old, but only the files we need.
    _git(place.parent, "clone", "-q", "--filter=blob:none", "--sparse", address, place.name)
    _git(place, "sparse-checkout", "set", "registry")
    return registry.combine(place / "registry")


class Publication:
    """One version of a skill on its way into the list. Making this only looks."""

    def __init__(self, place: Path, folder: Path, skill: Skill, files: Mapping[str, bytes]) -> None:
        """`place` is an empty folder, and `files` are those that `vetting` agrees with."""
        self.skill, self._folder, self._files = skill, folder, dict(files)
        self._place, self._list, self._copy = place, place / "list", place / "skill"
        self.me = account()
        self.index = get_list(self._list)
        self.name = f"{self.me.author}/{skill.name}"
        _is_the_same_account(self.index, self.me)
        self.repository = f"{self.me.login}/{skill.name}"
        self.model = self._look_for_the_model()
        # Whatever the list wouldn't take has to come up before anything is uploaded.
        self._entry(UNKNOWN, self._files)
        self.changes: list[str] = []
        self.is_published = self._look_for_the_version()
        if self.is_published:
            return
        self.is_new = self._look_for_the_repository()
        self.changes = self._stage()
        if self.changes and (folder / ".git").exists():
            changed = "\n".join(f"  {each}" for each in self.changes)
            raise Failed(
                f"{folder} is a Git repository of your own, so {APP_NAME} doesn't make commits for "
                f"it. These files aren't the same as in {self.source}:\n{changed}\n"
                "Commit and push them to its main branch, and publish again."
            )

    @property
    def source(self) -> str:
        return f"https://github.com/{self.repository}"

    def _look_for_the_version(self) -> bool:
        """Whether it is in the list. Raises Failed if that one has other files."""
        for each in self.index.versions(self.name):
            if each.version == self.skill.version:
                same = each.sha256 == library.combined(installing.hashes(self._files))
                if same:
                    return True
                raise Failed(
                    f"{self.name} {each.version} is in the list already, with other files. A "
                    "published version never changes. Write a higher `version` in skill.yaml."
                )
        return False

    @property
    def alike(self) -> list[str]:
        others = library.built_in_skills() + sorted({each.name for each in self.index.skills})
        return registry.lookalikes(self.name, others)

    def upload(self, say: Callable[[str], None]) -> str:
        """Someone has agreed to it. Returns the address of the pull request."""
        if self.model and not self.model.commit:
            say(f"Uploading the model to {self.model.address} ...")
            self.model.upload(f"{self.skill.name} {self.skill.version}")
            self._pin(self.model)
            self._stage()
        if self.is_new:
            say(f"Making {self.source} ...")
            name, about = self.skill.name, self.skill.description
            _github("POST", "user/repos", name=name, description=about)
        if _git(self._copy, "status", "--porcelain"):
            say(f"Uploading the files to {self.source} ...")
            _commit(self._copy, self.me, f"{self.skill.name} {self.skill.version}")
            _again(lambda: _git(self._copy, "push", "-q", "origin", "HEAD"))
        commit = _git(self._copy, "rev-parse", "HEAD")
        files = _again(lambda: self._online(commit))
        if files != self._files:
            raise Failed(
                f"GitHub's archive of {self.source} doesn't have the same files as {self._folder}. "
                "A file called .gitattributes can be the reason. Take it away."
            )
        entry = self._entry(commit, files)
        say(f"Asking for a place in the list of {UPSTREAM} ...")
        title = f"{self.name} {self.skill.version}"
        return propose(
            self._list,
            self.me,
            f"publish/{title.replace(' ', '/')}",
            title,
            f"{self.skill.description}\n\n{self.source}/tree/{commit}\n\n"
            f"Made by `{APP_NAME} publish`.",
            {
                f"skills/{self.name}/{self.skill.version}.yaml": _yaml(
                    entry.model_dump(exclude_none=True)
                )
            },
        )

    def _online(self, commit: str) -> dict[str, bytes]:
        """What people will get."""
        most = sum(map(len, self._files.values()))
        try:
            return installing.archived(self.repository, commit, most)
        except (OSError, installing.Unsafe) as error:
            raise Failed(f"GitHub's archive of {self.source} can't be used. {error}") from None

    def _entry(self, commit: str, files: Mapping[str, bytes]) -> Entry:
        described = {
            "schema_version": 1,
            "name": self.name,
            "version": self.skill.version,
            "source": self.source,
            "commit": commit,
            "sha256": library.combined(installing.hashes(files)),
            "bytes": sum(map(len, files.values())),
            "publisher_id": self.me.id,
            "manifest": yaml.safe_load(files["skill.yaml"]),
        }
        file = self._place / f"{self.skill.version}.yaml"
        file.write_text(_yaml(described), encoding="utf-8")
        return load_entry(file)

    def _look_for_the_model(self) -> "Weights | None":
        """A model in the folder goes to Hugging Face, and the skill then names it there."""
        folder = vetting.weights_in(self._folder, self.skill)
        if not folder:
            return None
        if (self._folder / ".git").exists():
            raise Failed(
                "The model is in the skill's folder, and has to go to Hugging Face. In a Git "
                f"repository of your own, {APP_NAME} doesn't change skill.yaml for that. Publish a "
                "copy of the folder without `.git`."
            )
        model = Weights(folder, vetting.check_weights(folder), self.skill.name)
        self._pin(model)
        return model

    def _pin(self, model: "Weights") -> None:
        """Say in skill.yaml where the model is online. The file in the author's folder stays."""
        there = f'weights: "{model.repository}@{model.commit or UNKNOWN}"'
        text = self._files["skill.yaml"].decode()
        text = re.sub(r"""\bweights:\s*("[^"]*"|'[^']*'|[^\s,}]+)""", lambda _: there, text)
        self._files["skill.yaml"] = text.encode()

    def _look_for_the_repository(self) -> bool:
        """Whether there is none yet. Raises Failed if there is one that isn't for this skill."""
        about = _github("GET", f"repos/{self.repository}", missing=True)
        if about is None:
            self._copy.mkdir()
            _git(self._copy, "init", "-q", "-b", "main")
            _git(self._copy, "remote", "add", "origin", f"{self.source}.git")
            return True
        if about["full_name"].lower() != self.repository.lower():
            raise Failed(f"{self.source} leads to {about['full_name']} now. Rename the skill.")
        if about["private"] or about["archived"]:
            how = "private" if about["private"] else "archived"
            raise Failed(f"{self.source} is {how}. Change that on GitHub, and publish again.")
        _git(self._place, "clone", "-q", "--depth", "1", f"{self.source}.git", self._copy.name)
        manifest = self._copy / "skill.yaml"
        name = rf"(?m)^name:\s*[\"']?{re.escape(self.skill.name)}[\"']?\s*(#.*)?$"
        if _git(self._copy, "ls-files") and not (
            manifest.is_file() and re.search(name, manifest.read_text(errors="replace"))
        ):
            raise Failed(
                f"{self.source} is something else already, and {APP_NAME} would replace its files. "
                "Give the skill another name, or rename that repository."
            )
        return False

    def _stage(self) -> list[str]:
        """Put the skill's files into the copy of its repository, and say what is different."""
        for path in self._copy.iterdir():
            if path.name == ".git":
                continue
            if path.is_dir() and not path.is_symlink():
                shutil.rmtree(path)
            else:
                path.unlink()
        installing.write(self._copy, self._files)
        _, skill = library.read(self._copy / "skill.yaml")
        if self.model and vetting.weights_in(self._copy, skill):
            raise Failed("In skill.yaml, `weights: ./...` has to be on a line of its own.")
        _git(self._copy, "add", "--all", "--force")
        words = {"A": "new", "D": "removed"}
        listed = _git(self._copy, "diff", "--cached", "--name-status", "--no-renames")
        lines = (line.split("\t") for line in listed.splitlines())
        return [f"{words.get(kind, 'changed')}: {name}" for kind, name in lines]


class Weights:
    """A model in a skill's folder, and its place on Hugging Face."""

    def __init__(self, folder: Path, files: list[Path], name: str) -> None:
        self._folder = folder
        self.files = {path.relative_to(folder).as_posix(): path for path in files}
        said = json.loads(_run(["hf", "auth", "whoami", "--format", "json"]))
        self.repository = f"{said.get('user') or said['name']}/{name}"
        self.address = f"{HUB}/{self.repository}"
        self.commit = self._find()

    def _find(self) -> str | None:
        """The newest commit there, if it has exactly this model."""
        about = hub(f"{self.repository}/revision/main")
        if about is None:
            return None
        commit = str(about["sha"])
        there = {
            each["path"]: each["lfs"]["oid"] if "lfs" in each else each["oid"]
            for each in hub(f"{self.repository}/tree/{commit}?recursive=true") or []
            if Path(each["path"]).suffix in (".json", ".safetensors")
        }
        if other := there.keys() - self.files.keys():
            raise Failed(
                f"{self.address} has other files already, such as {min(other)}, and they would "
                "become part of this model. Give the skill another name, or take them away there."
            )
        same = there.keys() == self.files.keys() and all(map(self._is, there.items()))
        return commit if same else None

    def _is(self, there: tuple[str, str]) -> bool:
        """Large files have a SHA-256 there, and small ones the hash that Git has for them."""
        name, known = there
        path = self.files[name]
        if len(known) == 64:
            with path.open("rb") as file:
                return hashlib.file_digest(file, "sha256").hexdigest() == known
        content = path.read_bytes()
        about = f"blob {len(content)}\0".encode()
        return hashlib.sha1(about + content, usedforsecurity=False).hexdigest() == known

    def upload(self, message: str) -> None:
        words = ["upload", self.repository, str(self._folder), ".", "--no-private"]
        # By name, because someone has seen and agreed to these, and there may be others.
        words += [part for name in self.files for part in ("--include", glob.escape(name))]
        _run(["hf", *words, "--commit-message", message], quiet=False)

        def find() -> str:
            if commit := self._find():
                return commit
            raise Failed(f"{self.address} doesn't have the model yet, or isn't public.")

        self.commit = _again(find)


def withdraw(place: Path, name: str, version: str, why: str) -> tuple[Account, dict[str, str]]:
    """The change that asks people not to install this version any more. This only looks. Raises
    Failed or FileError."""
    me, index = account(), get_list(place)
    entry = next((each for each in index.versions(name) if each.version == version), None)
    if entry is None:
        raise Failed(f"There is no {name} {version} in the list.")
    if entry.publisher_id != me.id:
        raise Failed(f"{name} belongs to {entry.author}, and you are {me.login} on GitHub.")
    if entry.withdrawn:
        raise Failed(f"{name} {version} is withdrawn already: {entry.withdrawn}")
    path = f"skills/{name}/{version}.yaml"
    file = place / "registry" / path
    text = f"{file.read_text(encoding='utf-8').rstrip()}\n{_yaml({'withdrawn': why})}"
    file.write_text(text, encoding="utf-8")
    load_entry(file)
    return me, {path: file.read_text(encoding="utf-8")}


def add_to_results(
    place: Path, new: Callable[[Account], Results], robot: Robot
) -> tuple[Account, Results]:
    """These results together with those that the same person has sent before, and the files of the
    arm if it is their own. This only looks. Raises Failed, FileError, OSError or ValueError."""
    me, index = account(), get_list(place)
    results = new(me)
    if library.is_shared(results.skill) and not any(
        each.version == results.version for each in index.versions(results.skill)
    ):
        raise Failed(f"There is no {results.skill} {results.version} in the list.")
    if results.own_arm:
        folder = place / "registry" / results.own_arm / "profile"
        if not (is_there := folder.exists()):
            sharing.copy(robot, folder)
        if why := sharing.what_is_wrong(folder, results):
            if is_there:
                why = (
                    f"Version {robot.profile.profile_version} of {results.arm} is in the list "
                    "already, with other files. Write a higher `profile_version` in "
                    f"{robot.file}, and test it again."
                )
            raise Failed(why)
    file = place / "registry" / results.place
    if file.is_file():
        before = load_results(file)
        if (before.submitter_id, before.skill_hash) != (me.id, results.skill_hash):
            raise Failed(f"{results.place} in the list is about other files, or by someone else.")
        tests = {each.began: each for each in (*results.tests, *before.tests)}
        if len(tests) == len(before.tests):
            raise Failed("All of these tests are in the list already.")
        results = results.model_copy(update={"tests": [tests[began] for began in sorted(tests)]})
    # Read again, so that whoever checks it can't find what we didn't.
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(written(results), encoding="utf-8")
    return me, load_results(file)


def written(results: Results) -> str:
    return _yaml(results.model_dump(exclude_defaults=True))


def propose(
    place: Path, me: Account, branch: str, title: str, about: str, files: Mapping[str, str]
) -> str:
    """Open a pull request with these files in `registry/`, or bring the one that is open up to
    date. `place` is from `get_list`. Returns its address. Raises Failed or FileError."""
    for name, text in files.items():
        path = place / "registry" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    index = registry.compiled(registry.combine(place / "registry"))
    (place / "registry/index.json").write_text(index, encoding="utf-8")
    _git(place, "add", "--force", "registry")  # an arm's folder can have any name
    _commit(place, me, title)
    copy = UPSTREAM
    if me.author != UPSTREAM.partition("/")[0]:  # nobody can have a copy of their own repository
        copy = _github("POST", f"repos/{UPSTREAM}/forks")["full_name"]
    # The branch is only for this, so whatever an earlier try left there can go.
    where = [f"https://github.com/{copy}.git", f"HEAD:refs/heads/{branch}"]
    _again(lambda: _git(place, "push", "-q", "--force", *where))
    pulls, head = f"repos/{UPSTREAM}/pulls", f"{me.login}:{branch}"
    if there := _github("GET", pulls, state="open", head=head):
        return str(there[0]["html_url"])
    made = _github("POST", pulls, title=title, head=head, base="main", body=about)
    return str(made["html_url"])


def _is_the_same_account(index: Index, me: Account) -> None:
    if any(each.publisher_id != me.id for each in index.skills if each.author == me.author):
        raise Failed(
            f"In the list, the name {me.author} belongs to another account on GitHub, which had it "
            f"before you. Ask in https://github.com/{UPSTREAM}/issues."
        )


def _yaml(data: object) -> str:
    return yaml.safe_dump(data, sort_keys=False, allow_unicode=True, width=1000)


def _commit(folder: Path, me: Account, message: str) -> None:
    _git(folder, "commit", "-q", "-m", message, me=me)


def _git(folder: Path, *words: str, me: Account | None = None) -> str:
    """With gh's login, and without any habits that someone has set up for their own work."""
    login = "credential.https://github.com.helper"
    settings = [f"{login}=", f"{login}=!gh auth git-credential", "commit.gpgsign=false"]
    settings += ["core.hooksPath=/dev/null", "core.autocrlf=false", "core.quotePath=false"]
    options = [part for each in settings for part in ("-c", each)]
    who = {}
    if me:
        parts = {"NAME": me.login, "EMAIL": me.address}
        whose = ("AUTHOR", "COMMITTER")
        who = {f"GIT_{each}_{part}": is_ for each in whose for part, is_ in parts.items()}
        who["TZ"] = "UTC"  # a commit says in which time zone it was made
    return _run(["git", *options, *words], folder, more=who)


def _github(method: str, path: str, *, missing: bool = False, **fields: str) -> Any:
    """What GitHub answers. If it may be `missing`, None says that it is."""
    given = [part for key, value in fields.items() for part in ("-f", f"{key}={value}")]
    command = ["gh", "api", "--hostname", "github.com", "--method", method, path, *given]
    try:
        return json.loads(_run(command))
    except Failed as error:
        if missing and "HTTP 404" in str(error):
            return None
        raise


def hub(path: str) -> Any:
    """What Hugging Face says to everyone, or None if there is no such public model."""
    try:
        return json.loads(registry.download(f"{HUB}/api/models/{path}", 5_000_000)[0])
    except urllib.error.HTTPError as error:
        if error.code in (http.HTTPStatus.NOT_FOUND, http.HTTPStatus.UNAUTHORIZED):
            return None
        raise Failed(f"Hugging Face doesn't answer: {error}") from None
    except OSError as error:
        raise Failed(f"Hugging Face doesn't answer: {error}") from None


def _run(
    command: list[str],
    folder: Path | None = None,
    *,
    quiet: bool = True,
    more: Mapping[str, str] = {},
) -> str:
    program, pipe = command[0], subprocess.PIPE if quiet else None
    try:
        done = subprocess.run(  # noqa: S603
            command,
            cwd=folder,
            stdin=subprocess.DEVNULL,
            stdout=pipe,
            stderr=pipe,
            encoding="utf-8",
            env={
                **vetting.for_git(),
                "GIT_TERMINAL_PROMPT": "0",
                "GH_PROMPT_DISABLED": "1",
                **more,
            },
        )
    except FileNotFoundError:
        where = {"gh": "https://cli.github.com", "hf": f"{HUB}/docs/huggingface_hub/guides/cli"}
        there = where.get(program, "https://git-scm.com")
        raise Failed(f"This needs the program `{program}`. It is at {there}") from None
    if done.returncode:
        logins = {"gh": "`gh auth login`", "hf": "`hf auth login`"}
        hint = (
            f" If you aren't signed in, {logins[program]} does that." if program in logins else ""
        )
        raise Failed(f"`{program}` didn't work.{hint}\n{(done.stderr or '').strip()}".strip())
    return (done.stdout or "").strip()


def _again[T](attempt: Callable[[], T]) -> T:
    """GitHub and Hugging Face can take a moment until something new is there."""
    for _ in range(TRIES - 1):
        try:
            return attempt()
        except Failed:
            time.sleep(PAUSE)
    return attempt()
