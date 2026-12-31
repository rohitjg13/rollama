#!/usr/bin/env python3
"""Check a pull request that changes `registry/`. Nothing of a robot skill is run here.

uv run scripts/check_registry.py FOLDER --login priya --id 12345678 --association CONTRIBUTOR

FOLDER is a copy of the repository as it would be with the change. This script has to come from
the main branch, and so does everything that it compares with. It writes the files of each new
version to `--out`, for a run in simulation without a network.
"""

import argparse
import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Iterator
from pathlib import Path

from ropaca import APP_NAME, folders, installing, library, registry, sharing, vetting
from ropaca.publishing import HUB, Failed, hub
from ropaca.robot import Robot
from ropaca.schemas import FileError, LearnedSkill
from ropaca.schemas.registry import Entry, Published, Results, load_entry

MAIN = Path(__file__).parents[1]

# What GitHub calls those who may merge, and those whose work was merged before.
MAINTAINERS = {"OWNER", "MEMBER", "COLLABORATOR"}
KNOWN = {*MAINTAINERS, "CONTRIBUTOR"}

# Each new version is downloaded and run.
MOST = 5

type Files = dict[str, bytes]


class Check:
    """What is wrong, and what only a person can decide."""

    def __init__(self, change: Path, login: str, number: int, association: str) -> None:
        self.change, self.login, self.id = change, login.lower(), number
        self.is_maintainer = association in MAINTAINERS
        self.wrong: list[str] = []
        self.ask: list[str] = []
        if association not in KNOWN:
            self.ask.append(f"This would be the first contribution by {login}.")

    def all(self, out: Path) -> None:
        before, after = _files(MAIN), _files(self.change)
        changed = {name for name in before.keys() | after if before.get(name) != after.get(name)}
        if outside := sorted(name for name in changed if not name.startswith("registry/")):
            self.ask.append(f"It also changes files outside of registry/, such as {outside[0]}.")
        kinds = ("skills/", "results/", "own-arms/", "index.json")
        ours = tuple(f"registry/{each}" for each in kinds)
        for name in sorted(changed - set(outside)):
            if not name.startswith(ours) or "/." in name:  # the index leaves out hidden files
                self.ask.append(f"It changes {name}.")
        if links := [name for name in after if (self.change / name).is_symlink()]:
            self.wrong.append(f"{links[0]} is a link. Put the file itself there.")
            return  # a link could lead to any file
        place = self.change / "registry"
        try:
            old, new = registry.combine(MAIN / "registry"), registry.combine(place)
            sent = registry.results(place)
        except FileError as error:
            self.wrong.append(str(error))
            return
        index = place / "index.json"
        if not index.is_file() or index.read_text(encoding="utf-8") != registry.compiled(new):
            self.wrong.append(
                "registry/index.json isn't made from these files. Run the same command again, or "
                "`uv run scripts/make_files.py` on top of the newest main branch."
            )
        added = self._versions(old.skills, new.skills, changed)
        for number, entry in enumerate(added):
            self._new(entry, old.skills, out / f"{number + 1}")
        self._own_arms(place, sent, changed, before)
        known = {each.place: each for each in registry.results(MAIN / "registry")}
        for name in known.keys() - {each.place for each in sent}:
            self.ask.append(f"It removes the results in {name}.")
        for each in sent:
            if each != known.get(each.place):
                self._results(each, known.get(each.place), new.skills)

    def _own_arms(self, place: Path, sent: list[Results], changed: set[str], before: Files) -> None:
        """Those that people have described themselves. Nobody here loads their models."""
        known = {each.own_arm: each.arm for each in sent if each.own_arm}
        touched = set()
        for name in sorted(changed):
            if not name.startswith("registry/own-arms/"):
                continue
            home = "/".join(name.split("/")[1:5])
            if home not in known:
                self.wrong.append(f"{name} doesn't belong to any results.")
                continue
            touched.add(home)
            if name.startswith(f"registry/{home}/profile/") and name in before:
                self.wrong.append(
                    f"It changes {name}, and an arm in the list never changes. A changed arm needs "
                    "a higher `profile_version`, and tests of its own."
                )
        for home in sorted(touched):
            for each in sent:
                if each.own_arm == home and (
                    why := sharing.what_is_wrong(place / home / "profile", each)
                ):
                    self.wrong.append(f"{each.place}: {why}")
            ours = folders.built_in("profiles") / known[home].partition("/")[2]
            if ours.is_dir():
                self.wrong.append(f"{home} has the name of an arm that comes with {APP_NAME}.")
            if not any(name.startswith(f"registry/{home}/") for name in before):
                self.ask.append(
                    f"{known[home]} is a new arm. Look at its files, whether its license allows "
                    "to share them, and whether its name could be taken for another arm."
                )

    def _versions(
        self, old: list[Published], new: list[Published], changed: set[str]
    ) -> list[Entry]:
        """The new ones. A published one may only be withdrawn."""
        before = {(each.name, each.version): each for each in old}
        after = {(each.name, each.version): each for each in new}
        for name, version in before.keys() - after.keys():
            self.wrong.append(
                f"{name} {version} is gone, and a published version has to stay in the list. Its "
                "author can withdraw it, and a maintainer can revoke it."
            )
        added = []
        for key, entry in after.items():
            path = f"registry/skills/{entry.name}/{entry.version}.yaml"
            if key not in before:
                added.append(load_entry(self.change / path))
            elif path in changed:
                known = before[key]
                same = entry.model_copy(update={"withdrawn": known.withdrawn})
                if same.model_dump_json() != known.model_dump_json():
                    self.wrong.append(f"In {path}, only `withdrawn` may change.")
                if entry.publisher_id != self.id:
                    self.ask.append(f"It changes {path}, which belongs to {entry.author}.")
        if len(added) > MOST:
            self.wrong.append(f"It has more than {MOST} new versions. Make several pull requests.")
            return []
        return added

    def _new(self, entry: Entry, old: list[Published], out: Path) -> None:
        what = f"{entry.name} {entry.version}"
        if (entry.author, entry.publisher_id) != (self.login, self.id):
            if not self.is_maintainer:
                self.wrong.append(
                    f"{what} can only come from the account {entry.author} with the number "
                    f"{entry.publisher_id}, and this is {self.login} with the number {self.id}."
                )
                return
            self.ask.append(
                f"{what} isn't yours. Compare {entry.publisher_id} with the `id` in "
                f"https://api.github.com/users/{entry.author}"
            )
        names = {each.name for each in old}
        if entry.name not in names and (
            alike := registry.lookalikes(entry.name, [*library.built_in_skills(), *sorted(names)])
        ):
            self.ask.append(f"The name {entry.name} is like {', '.join(alike)}.")
        try:
            there = in_repository(entry)
            files = installing.archived(entry.repository, entry.commit, entry.bytes)
            installing.is_those(files, entry)
            if there != {name: blob(content) for name, content in files.items()}:
                raise Failed(
                    "GitHub's archive has other files than its page shows, so nobody could see "
                    "what they get. A file called .gitattributes can be the reason."
                )
            installing.write(out, files)
            skill = vetting.check(out, files)
            installing.is_what_it_says(entry, out / "skill.yaml")
            if isinstance(skill, LearnedSkill):
                self.ask.append(
                    f"{what} is a neural network, and nobody runs it here. Look "
                    "whether its commit is in the main branch on Hugging Face, and not in a "
                    "request."
                )
                has_weights(out, skill)
        except (installing.Unsafe, Failed, FileError, OSError) as error:
            self.wrong.append(f"{what}: {error}")
            shutil.rmtree(out, ignore_errors=True)

    def _results(self, new: Results, old: Results | None, skills: list[Published]) -> None:
        if (new.submitter, new.submitter_id) != (self.login, self.id):
            self.ask.append(f"The results in {new.place} are by {new.submitter}.")
        if old:
            tests = {each.began: each for each in new.tests}
            if any(tests.get(each.began) != each for each in old.tests):
                self.wrong.append(f"{new.place} has to keep all tests that were in it, unchanged.")
        profile = folders.built_in("profiles") / new.arm / "profile.yaml"
        if profile.is_file():
            self._profile(new, old, Robot.load(profile))
        elif not new.own_arm:  # see _own_arms
            self.wrong.append(f"{new.place}: there is no arm {new.arm} in {APP_NAME}.")
        if library.is_shared(new.skill):
            entry = next(
                (e for e in skills if (e.name, e.version) == (new.skill, new.version)), None
            )
            if entry is None:
                self.wrong.append(f"{new.place}: there is no such version in the list.")
                return
            try:
                files = installing.archived(entry.repository, entry.commit, entry.bytes)
                installing.is_those(files, entry)
            except (installing.Unsafe, OSError) as error:
                self.wrong.append(f"{new.place}: {error}")
                return
            hashes = installing.hashes(files)
            tested = {name: known for name, known in hashes.items() if name not in library.ABOUT}
            same = library.combined(tested) == new.skill_hash
        elif new.skill in library.built_in_skills():
            folder, skill = library.skill(new.skill)
            if skill.version != new.version:
                self.ask.append(f"{new.place} is about another version than the one here.")
                return
            same = library.fingerprint(folder) == new.skill_hash
        else:
            self.wrong.append(f"{new.place}: there is no such robot skill.")
            return
        if not same:
            self.wrong.append(f"{new.place}: other files were tested than those of this version.")

    def _profile(self, new: Results, old: Results | None, robot: Robot) -> None:
        """Anyone can call their arm so101. These tests have to be about ours."""
        here = library.arm_fingerprint(robot)
        for test in new.tests:
            if test.profile_hash == here or (old and test in old.tests):
                continue
            if test.profile_version == robot.profile.profile_version:
                self.wrong.append(
                    f"{new.place}: another profile was tested than the {new.arm} of {APP_NAME}."
                )
            else:
                self.ask.append(
                    f"{new.place} is about version {test.profile_version} of the arm's profile, "
                    f"and here it is {robot.profile.profile_version}. Compare `profile_hash`."
                )


def in_repository(entry: Published) -> dict[str, str]:
    """The files of the commit, and Git's hash of each. Raises Failed if it isn't there.

    GitHub shows the commits of a repository's copies in it too, and anyone can make a copy. So look
    for it in the branches and tags."""
    with tempfile.TemporaryDirectory() as folder:
        bare = Path(folder)
        try:
            git(bare, "clone", "-q", "--bare", "--filter=blob:none", "--", entry.source, ".")
            commits = git(bare, "rev-list", "--branches", "--tags").split()
            listed = git(bare, "ls-tree", "-rz", entry.commit) if entry.commit in commits else ""
        except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
            raise Failed(f"The repository {entry.source} can't be read.") from None
    if entry.commit not in commits:
        raise Failed(f"The commit {entry.commit} isn't in any branch or tag of {entry.source}.")
    lines = (line.partition("\t") for line in listed.split("\0") if line)
    return {name: about.split()[-1] for about, _, name in lines}


def blob(content: bytes) -> str:
    """Git's own hash of a file."""
    about = f"blob {len(content)}\0".encode()
    return hashlib.sha1(about + content, usedforsecurity=False).hexdigest()


def has_weights(folder: Path, skill: LearnedSkill) -> None:
    if inside := vetting.weights_in(folder, skill):
        vetting.check_weights(inside)
        return
    where, _, commit = skill.model.weights.partition("@")
    listed = hub(f"{where}/tree/{commit}?recursive=true") or []
    if not any(each["path"].endswith(".safetensors") for each in listed):
        raise Failed(f"{HUB}/{where} has no public weights in the format safetensors there.")


def _files(folder: Path) -> Files:
    """What Git has there. It says where a link leads, and never follows one."""
    listed = git(folder, "ls-files", "-z")
    names = [name for name in listed.split("\0") if name]
    return {name: content for name in names for content in _content(folder / name)}


def _content(path: Path) -> Iterator[bytes]:
    if path.is_symlink():
        yield b"a link to " + os.fsencode(path.readlink())
    elif path.is_file():
        yield path.read_bytes()
    elif path.is_dir():
        yield b"another repository"


def git(folder: Path, *words: str) -> str:
    command, settings = ["git", *words], {**os.environ, "GIT_TERMINAL_PROMPT": "0"}
    return subprocess.run(  # noqa: S603
        command, cwd=folder, env=settings, check=True, capture_output=True, text=True, timeout=300
    ).stdout


def main() -> None:
    options = argparse.ArgumentParser(description=__doc__)
    options.add_argument("change", type=Path)
    options.add_argument("--login", required=True)
    options.add_argument("--id", type=int, required=True)
    options.add_argument("--association", required=True)
    options.add_argument("--out", type=Path, required=True)
    given = options.parse_args()
    check = Check(given.change.resolve(), given.login, given.id, given.association)
    check.all(given.out)
    for each in check.wrong:
        print(f"WRONG: {each}")
    for each in check.ask:
        print(f"FOR A MAINTAINER: {each}")
    if check.wrong:
        sys.exit("\nThis can't be merged. Correct what is wrong first.")
    if check.ask and not check.is_maintainer:
        sys.exit("\nNothing is wrong, but a maintainer has to look at this and merge it by hand.")
    print("\nAll rules are kept. That doesn't mean that the robot skill is safe.")


if __name__ == "__main__":
    main()
