"""Puts a shared skill on this computer, and takes it away again.

It is a stranger's program. So everything about it is checked while it is still only bytes in
memory, and nothing of it is ever run or imported here.
"""

import contextlib
import hashlib
import io
import json
import re
import shutil
import stat
import sys
import zipfile
from collections.abc import Iterator, Mapping
from pathlib import Path, PurePosixPath

from ropaca import folders, library, registry
from ropaca.schemas.files import fields
from ropaca.schemas.registry import Published

# Where GitHub has the files of one commit. Whoever made the skill may leave some of them out, with
# `export-ignore`, so the hash in the index has to be made from this too.
ARCHIVE = "https://codeload.github.com/{repository}/zip/{commit}"

MAX_FILES = 1000
AROUND = 1_000_000  # bytes that an archive may need for names and the like

# Only what is one and the same name on every system. macOS and Linux write accents differently.
NAME = re.compile(r"[A-Za-z0-9_.+@()=, -]*[A-Za-z0-9_+@()=-]")
# Python would run the first instead of the code that people can read, and the hash leaves it out.
# Git would run programs from the second.
NEVER = {library.IGNORED, ".git"}
# Reading one of these can run a program that is hidden in it. Weights come as safetensors. And
# Python takes the last ones rather than a file with the same name that people can read.
HIDES_CODE = {".pyc", ".pyo", ".pkl", ".pickle", ".pt", ".pth", ".ckpt", ".bin", ".so", ".pyd"}


class Unsafe(Exception):
    """The archive isn't what the index says, or it is a trap."""


@contextlib.contextmanager
def _alone() -> Iterator[None]:
    """Another ropaca waits here, or else `_tidy` would take away what this one is about to need."""
    folders.data().mkdir(parents=True, exist_ok=True)
    with (folders.data() / "installing.lock").open("a") as file:
        if sys.platform == "win32":
            import msvcrt

            msvcrt.locking(file.fileno(), msvcrt.LK_LOCK, 1)  # gives up after ten seconds
        else:
            import fcntl

            fcntl.flock(file, fcntl.LOCK_EX)
        yield


def install(entry: Published) -> None:
    """Whoever calls this has asked first. Raises OSError, Unsafe or FileError, and then everything
    is as it was."""
    address = ARCHIVE.format(repository=entry.repository, commit=entry.commit)
    data, _ = registry.download(address, entry.bytes + AROUND)
    files = unpacked(data, entry)
    with _alone():
        folder = library.files_of(entry)
        new = folder.with_name(f"{folder.name}.new")
        shutil.rmtree(new, ignore_errors=True)  # from when the power went out
        try:
            write(new, files)
            is_what_it_says(entry, new / "skill.yaml")
            # Some disks take two names for the same one.
            if library.fingerprint(new, without=()) != entry.sha256:
                raise Unsafe("Its files can't be stored on this disk as they are.")
            if not library.is_whole(entry):
                shutil.rmtree(folder, ignore_errors=True)
                new.rename(folder)
            # Only this makes it an installed skill, and until then the version before is the one.
            folders.write(library.receipt(entry.name), entry.model_dump_json(exclude_defaults=True))
        finally:
            shutil.rmtree(new, ignore_errors=True)
        _tidy()


@_alone()
def remove(name: str) -> None:
    """Raises NotInstalled."""
    file = library.receipt(name)
    if not file.is_file():
        library.entry(name)
    file.unlink()
    if not any(file.parent.iterdir()):
        file.parent.rmdir()
    _tidy()


def archived(repository: str, commit: str, most: int) -> dict[str, bytes]:
    """The files that GitHub has for a commit, with at most this many bytes. Raises OSError or
    Unsafe."""
    address = ARCHIVE.format(repository=repository, commit=commit)
    data, _ = registry.download(address, most + AROUND)
    return _contents(data, commit, most)


def unpacked(data: bytes, entry: Published) -> dict[str, bytes]:
    """The files in an archive from GitHub, by their paths. Raises Unsafe unless they are exactly
    those that the index means."""
    files = _contents(data, entry.commit, entry.bytes)
    is_those(files, entry)
    return files


def is_those(files: Mapping[str, bytes], entry: Published) -> None:
    """Raises Unsafe unless these are the files that the index means."""
    if sum(map(len, files.values())) != entry.bytes:
        raise Unsafe("Its size isn't the one in the index.")
    if library.combined(hashes(files)) != entry.sha256:
        raise Unsafe("Its files aren't those that the index means. Their hash is another one.")


def write(folder: Path, files: Mapping[str, bytes]) -> None:
    for name, content in files.items():
        file = folder / name
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_bytes(content)


def hashes(files: Mapping[str, bytes]) -> dict[str, str]:
    return {name: hashlib.sha256(content).hexdigest() for name, content in files.items()}


def wrong_name(path: str) -> str | None:
    """Why nobody may share a file with this path, to go after "a file"."""
    for part in path.split("/"):
        if not NAME.fullmatch(part):
            return "with a name that isn't allowed"
        if part.lower() in NEVER or PurePosixPath(part.lower()).suffix in HIDES_CODE:
            return "that could hide a program"
    return None


def _contents(data: bytes, commit: str, most: int) -> dict[str, bytes]:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            if archive.comment.decode("ascii", "replace") != commit:  # Git writes it there
                raise Unsafe("It isn't from the commit that the index names.")
            members = _members(archive, most)
            # Never more than it says, however much is packed into it.
            return {
                name: archive.open(member).read(member.file_size)
                for name, member in members.items()
            }
    except Unsafe:
        raise
    except Exception as error:  # whoever made this archive could choose which one
        raise Unsafe(f"The archive can't be read. {error}") from None


def _members(archive: zipfile.ZipFile, most: int) -> dict[str, zipfile.ZipInfo]:
    """What is in it, without unpacking anything."""
    members = archive.infolist()
    if len(members) > MAX_FILES:
        raise Unsafe(f"It has more than {MAX_FILES} files.")
    if sum(member.file_size for member in members) > most:
        raise Unsafe("It is larger than the index says.")
    found: dict[str, zipfile.ZipInfo] = {}
    seen: set[str] = set()
    tops: set[str] = set()
    for member in members:
        # All is in one folder, which GitHub names after the repository and the commit.
        whole = member.orig_filename
        top, _, name = whole.removesuffix("/").partition("/")
        tops.add(top)
        if why := wrong_name(whole.removesuffix("/")):
            raise Unsafe(f"It has a file {why}: {whole!a}.")
        if stat.S_IFMT(member.external_attr >> 16) not in (0, stat.S_IFREG, stat.S_IFDIR):
            raise Unsafe(f"It has a link, or something else that isn't a file: {whole!a}.")
        if whole.endswith("/"):
            continue
        if member.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
            raise Unsafe("It is packed in an unusual way.")  # zipfile sets no limit for others
        if not name or len(tops) > 1:
            raise Unsafe("Its files aren't all in one folder.")
        if name.lower() in seen:
            raise Unsafe(f"It has two files with the same name: {whole!a}.")
        seen.add(name.lower())
        found[name] = member
    return found


def is_what_it_says(entry: Published, file: Path) -> None:
    """People agreed to what the index says about it."""
    library.read(file)
    # As JSON, because to Python `true` and 1 are the same.
    said, has = (json.dumps(each, sort_keys=True) for each in (entry.manifest, fields(file)))
    if said != has:
        raise Unsafe("Its skill.yaml says something else than the index.")


def _tidy() -> None:
    """Remove the files that no installed skill has any more."""
    used = {entry.sha256 for entry in library.entries()}
    for folder in (folders.data() / "skill-files").glob("*"):
        if folder.name not in used:
            shutil.rmtree(folder, ignore_errors=True)
