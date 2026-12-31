"""The index of skills that people share: how it is made, and this computer's copy of it.

The rules about it are here and in `schemas/registry.py`, for the command line, for the checks on
new entries and for the website.
"""

import contextlib
import difflib
import functools
import http.client
import os
import re
import threading
import urllib.error
import urllib.request
from collections.abc import Iterable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from pydantic import AwareDatetime, ValidationError

from ropaca import APP_NAME, folders
from ropaca.schemas import FileError
from ropaca.schemas.base import Model
from ropaca.schemas.files import Problem, mistake_at
from ropaca.schemas.registry import (
    Index,
    Published,
    Results,
    load_entry,
    load_results,
    load_revoked,
)

ADDRESS = f"https://{APP_NAME}.rohitjg.com/index/v1.json"
VARIABLE = f"{APP_NAME.upper()}_INDEX"  # replaces it, with another address or a file

# Nothing comes over a connection that others can change, except from this computer itself.
SAFE = re.compile(r"https://|http://127\.0\.0\.1[:/]")

MAX_INDEX = 20_000_000
PATIENCE = 20.0  # seconds without any answer

# How old the copy may be when an installed skill runs, and how many seconds that may take. This is
# how people hear that a version was revoked.
OLD = timedelta(days=1)
VERY_OLD = timedelta(days=30)  # then people get to know
QUICK = 3.0

# Letters that look like others, once hyphens are left out.
LOOKS = str.maketrans({"-": None, "0": "o", "1": "l", "i": "l", "5": "s"})
ALIKE = 0.85

# Anyone can have the second one on GitHub, and others with one of these in them.
OURS = ("rohitjg13", APP_NAME)


class Copy(Model):
    address: str
    etag: str
    checked: AwareDatetime
    index: Index


def combine(folder: Path) -> Index:
    """The index of all files in `registry/`. Raises FileError if something is wrong with them."""
    problems: list[Problem] = []
    skills: list[Published] = []
    entries = folder / "skills"
    for file in sorted(entries.rglob("*")):
        if file.is_dir() or file.name.startswith("."):
            continue
        try:
            entry = load_entry(file)
            place = f"{entry.name}/{entry.version}.yaml"
            if file.relative_to(entries).as_posix() != place:
                fix = f"Its place is skills/{place}."
                raise mistake_at(file, ("name",), "The file is in the wrong place.", fix)
        except FileError as error:
            problems += error.problems
        else:
            fields = entry.model_dump(exclude={"schema_version"})
            skills.append(Published.model_validate(fields))
    try:
        revoked = load_revoked(folder / "revoked.yaml")
    except FileError as error:
        problems += error.problems
    if problems:
        raise FileError(*problems)
    skills.sort(key=lambda each: (each.name, each.number))
    try:
        return Index(schema_version=1, skills=skills, revoked=revoked)
    except ValidationError as error:
        why = error.errors()[0]["ctx"]
        raise FileError(Problem(folder, 1, "", why["problem"], why["fix"])) from None


def results(folder: Path) -> list[Results]:
    """All results that people have sent. Raises FileError if something is wrong with them."""
    problems: list[Problem] = []
    found = []
    own = (each for each in folder.glob("own-arms/*/*/*/results") if each.is_dir())
    for file in sorted(file for place in (folder / "results", *own) for file in place.rglob("*")):
        if file.is_dir() or file.name.startswith("."):
            continue
        try:
            each = load_results(file)
            if file.relative_to(folder).as_posix() != each.place:
                fix = f"Its place is {each.place}."
                raise mistake_at(file, ("skill",), "The file is in the wrong place.", fix)
        except FileError as error:
            problems += error.problems
        else:
            found.append(each)
    if problems:
        raise FileError(*problems)
    return found


def compiled(index: Index) -> str:
    """What is in the file `registry/index.json`."""
    return index.model_dump_json(exclude_defaults=True) + "\n"


def lookalikes(name: str, others: Iterable[str]) -> list[str]:
    """Skills by others that someone could take for this one. Built-in ones have no author. And
    ourselves, if its author's name looks like ours."""
    author, _, skill = name.rpartition("/")
    found = [us for us in OURS if author != OURS[0] and (us in author or _alike(author, us))]
    for other in others:
        whose, _, what = other.rpartition("/")
        if whose != author and (_alike(skill, what) or (whose and _alike(author, whose))):
            found.append(other)
    return found


def _alike(one: str, other: str) -> bool:
    a, b = (word.replace("rn", "m").replace("vv", "w").translate(LOOKS) for word in (one, other))
    return difflib.SequenceMatcher(None, a, b).ratio() >= ALIKE


def copy() -> Copy | None:
    """What was downloaded last, maybe from another address than now."""
    try:
        return Copy.model_validate_json(_file().read_bytes())
    except (OSError, ValidationError):
        return None


def why_revoked(entry: Published) -> str | None:
    """As far as this computer knows. It asks nobody."""
    last = copy()
    return last.index.why_revoked(entry.name, entry.version) if last else None


def refresh() -> Index:
    """The index as it is now. Raises OSError if it can't be had."""
    where, before = address(), copy()
    try:
        new = _remembering(_fetch(where, before), before)
    except ValidationError:
        why = f"What is at {where} isn't an index that this version of {APP_NAME} can read."
    except urllib.error.HTTPError as error:
        why = f"{where}: {error}"
    except OSError as error:
        why = f"{where}: {getattr(error, 'reason', error)}. Is this computer online?"
    else:
        folders.write(_file(), new.model_dump_json(exclude_defaults=True))
        return new.index
    raise OSError(f"The list of skills can't be downloaded. {why}")


def _remembering(new: Copy, before: Copy | None) -> Copy:
    """With every revocation that this computer knows already. If someone puts an older list there,
    by mistake or not, nothing harmful may run again."""
    if before is None or before.address != new.address:
        return new
    kept = [each for each in before.index.revoked if each not in new.index.revoked]
    there = {(each.name, each.version) for each in new.index.skills}
    names = {each.name for each in kept}
    gone = [
        each
        for each in before.index.skills
        if each.name in names and (each.name, each.version) not in there
    ]
    index = Index(
        schema_version=1,
        skills=[*new.index.skills, *gone],
        revoked=[*new.index.revoked, *kept],
    )
    return new.model_copy(update={"index": index})


def too_old() -> str | None:
    """What to say if this computer hasn't heard of revoked skills for a long time."""
    last = copy()
    if last and datetime.now(UTC) - last.checked < VERY_OLD:
        return None
    since = f"since {last.checked.astimezone():%d %B %Y}" if last else "yet"
    return (
        f"The list of shared skills couldn't be downloaded {since}. "
        f"So {APP_NAME} may not know that a skill turned out to be harmful."
    )


@functools.cache  # once for each program that runs
def look_again() -> None:
    """Refresh a copy that is old, or go on without if that doesn't work at once."""
    last = copy()
    if last and last.address == address() and abs(datetime.now(UTC) - last.checked) < OLD:
        return

    def quietly() -> None:
        with contextlib.suppress(OSError):
            refresh()

    # A thread, because looking up an address has no time limit of its own.
    thread = threading.Thread(target=quietly, daemon=True)
    thread.start()
    thread.join(QUICK)


def address() -> str:
    return os.environ.get(VARIABLE) or ADDRESS


class _Moved(urllib.request.HTTPRedirectHandler):
    """Every step on the way has to be safe, not only the last one."""

    def redirect_request(self, *known: Any) -> urllib.request.Request | None:
        if not SAFE.match(known[-1]):
            raise OSError("It was moved to an address that isn't safe.")
        return super().redirect_request(*known)


def download(address: str, most: int, etag: str = "") -> tuple[bytes, str]:
    """What is there, and its ETag. Raises OSError, also if it is larger than `most` bytes."""
    if not SAFE.match(address):
        raise OSError("An address has to begin with https://")
    headers = {"User-Agent": APP_NAME} | ({"If-None-Match": etag} if etag else {})
    request = urllib.request.Request(address, headers=headers)  # noqa: S310 - see SAFE
    try:
        with urllib.request.build_opener(_Moved).open(request, timeout=PATIENCE) as answer:
            data: bytes = answer.read(most + 1)
            if len(data) > most:
                raise OSError("It is larger than it should be.")
            return data, answer.headers.get("ETag", "")
    except urllib.error.HTTPError as error:
        error.close()
        raise
    except http.client.HTTPException as error:
        raise OSError(f"The connection broke. {error}") from None


def _fetch(address: str, before: Copy | None) -> Copy:
    now = datetime.now(UTC)
    if "://" not in address:
        index = Index.model_validate_json(Path(address).expanduser().read_bytes())
        return Copy(address=address, etag="", checked=now, index=index)
    known = before if before and before.address == address else None
    try:
        data, etag = download(address, MAX_INDEX, known.etag if known else "")
    except urllib.error.HTTPError as error:
        if known and error.code == http.HTTPStatus.NOT_MODIFIED:
            return known.model_copy(update={"checked": now})
        raise
    index = Index.model_validate_json(data)
    return Copy(address=address, etag=etag, checked=now, index=index)


def _file() -> Path:
    return folders.data() / "index.json"
