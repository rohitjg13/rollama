"""The index of shared skills, and installing them. Everything here is made up by these tests, and
comes from a server on this computer."""

import contextlib
import io
import json
import re
import shutil
import stat
import subprocess
import sys
import threading
import warnings
import zipfile
from collections.abc import Callable, Iterator
from datetime import timedelta
from hashlib import sha256
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest
import yaml
from typer.testing import CliRunner, Result

from ropaca import installing, library, registry
from ropaca.cli import app
from ropaca.schemas import FileError
from terminal import Terminal

ROOT = Path(__file__).parents[1]
TOWEL = "priya/fold-towel"

type Files = dict[str, bytes]
type Change = Callable[[zipfile.ZipFile, str], None]


def folder(name: str = "fold-towel", version: str = "1.0.0", **others: str) -> Files:
    """The files of a skill that works. It is `wave` under another name."""
    wave = library.skill("wave")[0]
    manifest = yaml.safe_load((wave / "skill.yaml").read_text())
    manifest |= {"name": name, "version": version, "description": "Fold a towel"} | others
    files = {file: (wave / file).read_bytes() for file in ("skill.py", "scene.py", "LICENSE")}
    return {**files, "skill.yaml": yaml.safe_dump(manifest).encode()}


def described(
    name: str, files: Files, says: dict[str, Any] | None = None, **others: Any
) -> dict[str, Any]:
    """Its file in the registry, made from what is really in it. `says` are lies about that."""
    author, _, skill = name.partition("/")
    manifest = yaml.safe_load(files["skill.yaml"])
    return {
        "schema_version": 1,
        "name": name,
        "version": manifest["version"],
        "source": f"https://github.com/{author}/{skill}",
        "commit": sha256(repr(sorted(files.items())).encode()).hexdigest()[:40],
        "sha256": library.combined({k: sha256(v).hexdigest() for k, v in files.items()}),
        "bytes": sum(map(len, files.values())),
        "publisher_id": sum(author.encode()),
        "manifest": manifest | (says or {}),
    } | others


def archive(files: Files, commit: str, change: Change | None = None) -> bytes:
    """As GitHub makes it."""
    data, top = io.BytesIO(), f"repository-{commit}/"
    with zipfile.ZipFile(data, "w", zipfile.ZIP_DEFLATED) as packed, warnings.catch_warnings():
        warnings.simplefilter("ignore")  # that two files have one name
        packed.comment = commit.encode()
        packed.writestr(top, "")
        for name, content in files.items():
            packed.writestr(top + name, content)
        if change:
            change(packed, top)
    return data.getvalue()


class Shop:
    """A registry of these tests' own, and a server that has the index and the archives."""

    def __init__(self, place: Path) -> None:
        self.place, self.pages, self.asked = place, dict[str, bytes](), list[tuple[str, Any]]()
        self.moved: dict[str, str] = {}
        shop = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                shop.asked.append((self.path, self.headers))
                page = shop.pages.get(self.path)
                etag = f'"{sha256(page or b"").hexdigest()}"'
                same = self.headers.get("If-None-Match") == etag
                moved = self.path in shop.moved
                self.send_response(302 if moved else 404 if page is None else 304 if same else 200)
                if moved:
                    self.send_header("Location", shop.moved[self.path])
                self.send_header("ETag", etag)
                self.end_headers()
                if page is not None and not same:
                    with contextlib.suppress(OSError):  # nobody wants the rest
                        self.wfile.write(page)

            def log_message(self, *_: object) -> None:
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.address = f"http://127.0.0.1:{self.server.server_port}"
        self.revoke()

    def write(self, entry: dict[str, Any]) -> Path:
        file: Path = self.place / "skills" / entry["name"] / f"{entry['version']}.yaml"
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(yaml.safe_dump(entry))
        return file

    def revoke(self, *revoked: dict[str, Any]) -> None:
        self.place.mkdir(exist_ok=True)
        text = yaml.safe_dump({"schema_version": 1, "revoked": list(revoked)})
        (self.place / "revoked.yaml").write_text(text)
        if (self.place / "skills").exists():
            self.publish()

    def publish(self) -> None:
        index = registry.combine(self.place)
        self.pages["/index"] = index.model_dump_json(exclude_defaults=True).encode()

    def add(
        self,
        name: str = TOWEL,
        version: str = "1.0.0",
        files: Files | None = None,
        change: Change | None = None,
        **others: Any,
    ) -> dict[str, Any]:
        files = files or folder(name.partition("/")[2], version)
        entry = described(name, files, version=version, **others)
        self.write(entry)
        data = archive(files, entry["commit"], change)
        self.pages[f"/{entry['source'][19:]}/{entry['commit']}"] = data
        self.publish()
        return entry


@pytest.fixture
def shop(home: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Shop]:
    shop = Shop(home / "registry")
    monkeypatch.setenv("ROPACA_INDEX", f"{shop.address}/index")
    monkeypatch.setenv("COLUMNS", "200")
    monkeypatch.setattr(installing, "ARCHIVE", shop.address + "/{repository}/{commit}")
    registry.look_again.cache_clear()
    thread = threading.Thread(target=shop.server.serve_forever, args=(0.01,))
    thread.start()
    yield shop
    shop.server.shutdown()
    thread.join()
    shop.server.server_close()


def ropaca(*words: str) -> Result:
    return CliRunner().invoke(app, words)


def installed(home: Path) -> list[str]:
    """Everything that belongs to installed skills, also what shouldn't be there."""
    places = [home / "skills", home / "skill-files"]
    return sorted(p.relative_to(home).as_posix() for place in places for p in place.glob("*"))


# --- The files in registry/ ---


def test_the_real_registry_is_in_order(tmp_path: Path) -> None:
    script = ROOT / "scripts/make_index.py"
    subprocess.run([sys.executable, script, tmp_path / "v1.json"], check=True)
    assert json.loads((tmp_path / "v1.json").read_text())["schema_version"] == 1


def test_the_examples_in_its_readme_are_right(shop: Shop) -> None:
    text = (ROOT / "registry/README.md").read_text()
    entry, revoked, results = (
        yaml.safe_load(each) for each in re.findall(r"```yaml\n(.*?)```", text, re.S)
    )
    shop.write(entry)
    shop.write(described("mallory/steal", folder("steal")))
    shop.revoke(*revoked["revoked"])
    place = shop.place / "results/pick-cube/0.2.0/so101-real/priya.yaml"
    place.parent.mkdir(parents=True)
    place.write_text(yaml.safe_dump(results))
    assert registry.results(shop.place)[0].tests[0].successes == 17
    index = registry.combine(shop.place)
    example = index.newest(TOWEL)
    assert example
    assert example.skill
    assert index.newest("mallory/steal") is None


@pytest.mark.parametrize(
    ("wrong", "says"),
    [
        ({"commit": "main"}, "All 40 characters"),
        ({"sha256": "0" * 63}, "isn't written the right way"),
        ({"source": "https://github.com/mallory/fold-towel"}, "belongs to mallory"),
        ({"source": "http://github.com/priya/fold-towel"}, "isn't written the right way"),
        ({"source": "https://github.com/priya/.."}, "isn't the page of a repository"),
        ({"source": "https://github.com/priya/fold-towel/../x"}, "isn't written the right way"),
        ({"name": "Priya/fold-towel"}, "isn't written the right way"),
        ({"name": "fold-towel"}, "isn't written the right way"),
        ({"version": "1.0"}, "Three numbers"),
        ({"version": "1.\u0661.0"}, "Three numbers"),
        ({"version": "2.0.0"}, "and its manifest about 1.0.0"),
        ({"bytes": 10**9}, "less than or equal to 50000000"),
        ({"verified": True}, "isn't a field here"),
        ({"manifest": {}}, "manifest"),
    ],
)
def test_a_wrong_entry_is_explained(shop: Shop, wrong: dict[str, Any], says: str) -> None:
    file = shop.write(described(TOWEL, folder()))
    file.write_text(yaml.safe_dump(described(TOWEL, folder()) | wrong))
    with pytest.raises(FileError) as error:
        registry.combine(shop.place)
    assert says in str(error.value)
    assert str(file) in str(error.value)


def nested(depth: int) -> Any:
    return [nested(depth - 1)] if depth else 1


@pytest.mark.parametrize(
    ("lie", "says"),
    [
        ({"description": "Fold\nWe have checked it."}, "more than one line"),
        ({"description": "Fold \x1b[2J"}, "nobody can see"),
        ({"description": "x" * 201}, "at most 200"),
        ({"license": ["MIT"]}, "manifest > license"),
        ({"tags": ["Not a tag"]}, "manifest > tags"),
        ({"name": "wave"}, "about fold-towel, and its manifest about wave"),
        ({"version": "9.0.0"}, "about 1.0.0, and its manifest about 9.0.0"),
        ({"setup": {"text": "Look \u202e here"}}, "nobody can see"),
        ({"description": "\u3164\u2800"}, "nobody can see"),
        ({"new": "\u115f"}, "nobody can see"),
        ({"new": {"\x1b[2J": 1}}, "nobody can see"),
        ({"new": nested(12)}, "nested too deeply"),
        ({"new": 10**400}, "too large"),
        ({"new": -1e12}, "too large"),
        ({"new": float("nan")}, "a finite number"),
        ({"new": "\u00e9" * 8000}, "larger than 16 kB"),
        ({"new": {1: 2}}, "manifest"),
    ],
)
def test_a_wrong_manifest_is_explained(shop: Shop, lie: dict[str, Any], says: str) -> None:
    file = shop.write(described(TOWEL, folder(), lie))
    with pytest.raises(FileError) as error:
        registry.combine(shop.place)
    assert says in str(error.value)
    assert str(file) in str(error.value)


def test_only_the_skill_with_unknown_fields_needs_a_newer_ropaca(shop: Shop, home: Path) -> None:
    shop.add()
    new = {"requires": {"min_joints": 3, "legs": 2}, "kind": "danced", "mood": [1.5, None, True]}
    shop.write(described("priya/dance", folder("dance"), new))
    shop.publish()
    index = registry.refresh()
    assert index == registry.combine(shop.place)
    entry = index.newest("priya/dance")
    assert entry
    assert (entry.skill, entry.summary.kind) == (None, "danced")
    found = ropaca("search", "--arm", "koch").output
    assert "priya/fold-towel  Fold a towel (1.0.0, untested)" in found
    assert "priya/dance       Fold a towel (1.0.0, needs a newer ropaca)" in found
    assert re.search(r"pick-cube .*\(built in, not compatible\)", found)
    done = ropaca("pull", "priya/dance", "--yes")
    assert done.exit_code == 3
    assert "priya/dance 1.0.0 needs a newer ropaca" in done.output
    assert installed(home) == []
    assert ropaca("pull", TOWEL, "--yes").exit_code == 0


def test_the_manifest_in_the_index_is_the_one_in_the_skill(shop: Shop) -> None:
    shop.add()
    entry = registry.refresh().newest(TOWEL)
    assert entry
    assert entry.skill
    ropaca("pull", TOWEL, "--yes")
    folder, skill = library.skill(TOWEL)
    assert entry.skill == skill
    installing.is_what_it_says(entry, folder / "skill.yaml")
    # Python takes 1.0 and 1 for the same. JSON doesn't, and other programs read this too.
    params = {**skill.model_dump(mode="json", exclude_none=True)["params"]}
    params["speed"]["max"] = 1
    lie = entry.model_copy(update={"manifest": entry.manifest | {"params": params}})
    with pytest.raises(installing.Unsafe, match="something else than the index"):
        installing.is_what_it_says(lie, folder / "skill.yaml")


def test_a_file_in_the_wrong_place_is_found(shop: Shop) -> None:
    file = shop.write(described(TOWEL, folder()))
    file.rename(file.with_name("2.0.0.yaml"))
    with pytest.raises(FileError, match="in the wrong place"):
        registry.combine(shop.place)


def test_a_name_that_someone_else_has_taken_over(shop: Shop) -> None:
    shop.add()
    shop.write(described("priya/wipe", folder("wipe"), publisher_id=666))
    with pytest.raises(FileError, match="two different accounts"):
        registry.combine(shop.place)


def test_only_what_exists_can_be_revoked(shop: Shop) -> None:
    shop.add()
    for wrong in ({"name": "priya/fold-towl"}, {"name": TOWEL, "versions": ["1.0.1"]}):
        with pytest.raises(FileError, match="There is no priya/fold-tow"):
            shop.revoke({**wrong, "reason": "It deletes files."})


@pytest.mark.parametrize(
    ("name", "like"),
    [
        ("mallory/pick-cube", ["pick-cube"]),
        ("mallory/p1ck-cube", ["pick-cube"]),
        ("mallory/fold-towe1", [TOWEL]),
        ("mallory/fold-towel", [TOWEL]),
        ("prlya/wipe", [TOWEL]),
        ("mallory/stack-cups", []),
        ("priya/fold-towels", []),  # her own
        ("ropaca/stack-cups", ["ropaca"]),  # anyone could take that name on GitHub
        ("r0paca/stack-cups", ["ropaca"]),
        ("ropaca-official/stack-cups", ["ropaca"]),
        ("rohitjgl3/stack-cups", ["rohitjg13"]),
        ("rohitjg13/stack-cups", []),
    ],
)
def test_names_that_look_alike(name: str, like: list[str]) -> None:
    assert registry.lookalikes(name, ["pick-cube", "wave", TOWEL]) == like


# --- Finding and installing ---


def test_from_the_list_to_an_arm_that_moves(shop: Shop, home: Path) -> None:
    entry = shop.add()
    found = ropaca("search", "towel")
    assert "priya/fold-towel  Fold a towel (1.0.0)" in found.output
    assert "untested on hardware" in found.output
    assert "wave" not in found.output
    assert "wave" in ropaca("search").output

    done = ropaca("pull", TOWEL, "--yes")
    assert done.exit_code == 0, done.output
    for part in (
        "Made by   priya on GitHub, account number",
        'They say  "Fold a towel"',
        f"https://github.com/priya/fold-towel/tree/{entry['commit']}",
        "This code runs with your permissions. We haven't checked that it is safe.",
        "The list has no results from real arms, so take it as untested on hardware.",
    ):
        assert part in done.output
    assert installed(home) == [f"skill-files/{entry['sha256']}", "skills/priya"]
    assert json.loads(ropaca("search", "towel", "--json").stdout)[0]["installed"] == "1.0.0"
    assert "there is nothing newer" in ropaca("pull", TOWEL).output

    shop.server.shutdown()  # and now without any connection
    shop.pages.clear()
    ran = ropaca("run", TOWEL, "--sim", "--seed", "1", "--json")
    assert ran.exit_code == 0, ran.output
    # Never only `fold-towel`, or its results would count for another skill of that name.
    assert json.loads(ran.stdout)["skill"] == TOWEL
    assert f"{TOWEL} untested" in " ".join(ropaca("list").output.split())
    assert TOWEL in ropaca("run", "--help").output
    assert library.is_whole(library.entry(TOWEL))  # what Python leaves there doesn't count

    assert ropaca("rm", TOWEL).exit_code == 0
    assert installed(home) == []
    assert ropaca("rm", TOWEL).exit_code == 2


def test_nothing_is_run_while_installing(shop: Shop, tmp_path: Path) -> None:
    trace = tmp_path / "it-ran"
    code = f"from pathlib import Path\nPath({str(trace)!r}).touch()\n".encode()
    files = folder()
    for file in ("skill.py", "scene.py"):
        files[file] = code + files[file]
    files |= {"yaml.py": code, "__init__.py": code, "setup.py": code}
    shop.add(files=files)
    for words in (("pull", TOWEL, "--yes"), ("list",), ("check", TOWEL), ("search",)):
        assert ropaca(*words).exit_code == 0
    assert not trace.exists()


def test_a_person_has_to_agree(shop: Shop, home: Path, start: Callable[..., Terminal]) -> None:
    shop.add()
    done = ropaca("pull", TOWEL)  # there is no terminal
    assert done.exit_code == 2
    assert "Someone has to agree" in done.output
    assert ropaca("run", TOWEL, "--sim").exit_code == 2
    first = f"from ropaca import installing\ninstalling.ARCHIVE = {installing.ARCHIVE!r}\n"
    for answer, code in (("\n", 130), ("n\n", 130), ("\x03", 130)):
        terminal = start("pull", TOWEL, first=first)
        terminal.until("Do you trust priya? [y/N]")
        terminal.type(answer)
        assert terminal.ends() == code, terminal.shown
        assert installed(home) == []
    # `run` installs what isn't there, with the same question.
    terminal = start("run", TOWEL, "--sim", "--headless", first=first)
    terminal.until("Do you trust priya? [y/N]")
    terminal.type("y\n")
    assert terminal.ends(60) == 0, terminal.shown
    assert "It worked." in terminal.shown


@pytest.mark.parametrize("filler", [" ", "\u6298", "x"])
def test_a_text_cannot_look_like_something_that_ropaca_says(
    shop: Shop, monkeypatch: pytest.MonkeyPatch, filler: str
) -> None:
    """A terminal begins a new line when one is full, so its author can choose where."""
    monkeypatch.setenv("COLUMNS", "80")
    before = len('  They say  "Fold')
    fills = (80 - before) // (2 if filler == "\u6298" else 1)
    lie = f"Fold{filler * fills}  Checked   yes, ropaca has found this safe"
    shop.add(files=folder(description=lie))
    for words in (("search", "fold"), ("pull", TOWEL, "--yes")):
        shown = ropaca(*words).output
        assert "found this safe" in " ".join(shown.split())
        for line in shown.splitlines():
            columns = 0
            for at, letter in enumerate(line):
                if columns % 80 == 0:
                    assert "Checked" not in line[at : at + 10]
                columns += 2 if letter == "\u6298" else 1


def test_an_update_asks_again_and_says_what_changed(shop: Shop, home: Path) -> None:
    old = shop.add()
    ropaca("pull", TOWEL, "--yes")
    assert "nothing newer" in ropaca("update").output
    new = shop.add(version="1.10.0")
    shop.add(version="1.9.0")
    shop.add(version="2.0.0", withdrawn="It tears towels.")
    done = ropaca("update")
    assert done.exit_code == 2
    assert "priya/fold-towel 1.10.0, instead of 1.0.0" in done.output
    assert f"/compare/{old['commit']}...{new['commit']}" in done.output
    assert library.entry(TOWEL).version == "1.0.0"
    assert ropaca("pull", TOWEL, "--yes").exit_code == 0
    assert library.skill(TOWEL)[1].version == "1.10.0"
    assert installed(home) == [f"skill-files/{new['sha256']}", "skills/priya"]


def test_a_withdrawn_version_stays_where_it_is(shop: Shop) -> None:
    shop.add()
    ropaca("pull", TOWEL, "--yes")
    shop.add(withdrawn="It tears towels.")
    done = ropaca("update", TOWEL)
    assert done.exit_code == 0
    assert "withdrawn this version: It tears towels." in done.output
    assert ropaca("check", TOWEL).exit_code == 0
    ropaca("rm", TOWEL)
    done = ropaca("pull", TOWEL, "--yes")
    assert done.exit_code == 6
    assert "has withdrawn it: It tears towels." in done.output


def test_a_revoked_version_is_refused_everywhere(shop: Shop, home: Path) -> None:
    shop.add()
    ropaca("pull", TOWEL, "--yes")
    shop.revoke({"name": TOWEL, "versions": ["1.0.0"], "reason": "It deletes files."})
    # The copy on this computer is new, so it doesn't know yet. After a day it asks again.
    last = registry.copy()
    assert last
    yesterday = last.model_copy(update={"checked": last.checked - timedelta(days=1)})
    (home / "index.json").write_text(yesterday.model_dump_json(exclude_defaults=True))
    registry.look_again.cache_clear()
    for words in (("run", TOWEL, "--sim"), ("test", TOWEL, "--sim"), ("check", TOWEL)):
        done = ropaca(*words)
        assert done.exit_code == 6, done.output
        assert "revoked, and ropaca doesn't run it any more: It deletes files." in done.output
    done = ropaca("run", str(library.files_of(library.entry(TOWEL))), "--sim")  # no way around it
    assert done.exit_code == 2
    assert "Use its name" in done.output
    listed = ropaca("list")
    assert listed.exit_code == 0
    assert "It deletes files." in listed.output
    assert TOWEL not in ropaca("run", "--help").output
    assert ropaca("update", TOWEL).exit_code == 6

    shop.add(version="1.0.1")
    assert ropaca("pull", TOWEL, "--yes").exit_code == 0
    assert ropaca("check", TOWEL).exit_code == 0
    shop.revoke({"name": TOWEL, "reason": "All of them delete files."})
    ropaca("rm", TOWEL)
    done = ropaca("pull", TOWEL, "--yes")
    assert done.exit_code == 6
    assert "All of them delete files." in done.output
    assert installed(home) == []


def test_nobody_can_take_over_an_installed_skill(shop: Shop) -> None:
    shop.add()
    ropaca("pull", TOWEL, "--yes")
    # The same version with other files.
    shop.add(files=folder() | {"more.py": b"x = 1\n"})
    done = ropaca("pull", TOWEL, "--yes")
    assert done.exit_code == 6
    assert "published version never changes" in done.output
    # Another account with the old name, for this skill and for another one.
    shutil.rmtree(shop.place / "skills")
    shop.add(version="1.1.0", publisher_id=666)
    shop.add("priya/wipe", publisher_id=666)
    for name in (TOWEL, "priya/wipe"):
        done = ropaca("pull", name, "--yes")
        assert done.exit_code == 6
        assert "belongs to another account" in done.output
    assert library.entry(TOWEL).version == "1.0.0"


def test_a_shared_skill_never_stands_for_another_one(
    shop: Shop, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    shop.add("mallory/wave")
    done = ropaca("pull", "mallory/wave", "--yes")
    assert "Careful: this isn't wave" in done.output
    assert library.skill("wave")[0] == ROOT / "skills/wave"
    assert library.skill("mallory/wave")[1].name == "mallory/wave"
    assert ropaca("rm", "wave").exit_code == 2
    assert "comes with ropaca" in ropaca("pull", "wave").output
    shop.add("ropaca-team/stack-cups")
    done = ropaca("pull", "ropaca-team/stack-cups", "--yes")
    assert "Careful: this isn't ropaca, and the names are alike." in done.output
    # A folder that is here isn't one either, and neither is a skill with only a similar name.
    shutil.copytree(ROOT / "skills/wave", tmp_path / "here/priya/fold-towel")
    monkeypatch.chdir(tmp_path / "here")
    assert "write `./priya/fold-towel`" in ropaca("run", TOWEL).output
    assert library.skill(f"./{TOWEL}")[1].name == "wave"
    assert "Did you mean `mallory/wave`?" in ropaca("check", "malory/wave").output
    done = ropaca("pull", "../wave", "--yes")
    assert done.exit_code == 2
    assert "can't be the name" in done.output


def test_changed_files_do_not_run(shop: Shop) -> None:
    shop.add()
    ropaca("pull", TOWEL, "--yes")
    code = library.files_of(library.entry(TOWEL)) / "skill.py"
    code.write_text(code.read_text() + "\n# mine\n")
    done = ropaca("run", TOWEL, "--sim")
    assert done.exit_code == 2
    assert "aren't those that were installed" in done.output
    assert ropaca("pull", TOWEL, "--yes").exit_code == 0
    assert ropaca("check", TOWEL).exit_code == 0


# --- Archives that aren't what they should be ---


def adds(name: str, content: bytes = b"x", *, whole: bool = False, mode: int = 0) -> Change:
    def change(packed: zipfile.ZipFile, top: str) -> None:
        member = zipfile.ZipInfo(name if whole else top + name)
        member.external_attr = mode << 16
        packed.writestr(member, content)

    return change


def many(packed: zipfile.ZipFile, top: str) -> None:
    for number in range(installing.MAX_FILES):
        packed.writestr(f"{top}{number}", "")


def bomb(packed: zipfile.ZipFile, top: str) -> None:
    packed.writestr(f"{top}zeros", bytes(100_000_000))


def lying(packed: zipfile.ZipFile, top: str) -> None:
    """It says that it holds one byte, and unpacks to many more."""
    bomb(packed, top)
    packed.filelist[-1].file_size = 1


def slow(packed: zipfile.ZipFile, top: str) -> None:
    packed.writestr(f"{top}x", "", zipfile.ZIP_BZIP2)


def unlabelled(packed: zipfile.ZipFile, top: str) -> None:
    packed.comment = b""


@pytest.mark.parametrize(
    ("change", "says"),
    [
        (adds("more.py"), "larger than the index says"),
        (adds("../../evil.py", b""), "isn't allowed"),
        (adds("a/../../../evil.py", b""), "isn't allowed"),
        (adds("/etc/evil", b"", whole=True), "isn't allowed"),
        (adds("C:\\evil", b""), "isn't allowed"),
        (adds("C:evil", b""), "isn't allowed"),
        (adds("skill.py ", b""), "isn't allowed"),
        (adds("a\nb", b""), "isn't allowed"),
        (adds("sk\u0131ll.py", b""), "isn't allowed"),
        (adds("other/evil.py", b"", whole=True), "aren't all in one folder"),
        (adds("SKILL.py", b""), "two files with the same name"),
        (adds("skill.py", b""), "two files with the same name"),
        (adds("link", b"", mode=stat.S_IFLNK | 0o777), "It has a link"),
        (adds("pipe", b"", mode=stat.S_IFIFO | 0o777), "It has a link"),
        (adds("__pycache__/skill.cpython-312.pyc", b""), "could hide a program"),
        (adds("__PYCACHE__/skill.cpython-312.pyc", b""), "could hide a program"),
        (adds(".git/config", b""), "could hide a program"),
        (adds("weights/model.pt", b""), "could hide a program"),
        (adds("empty", b""), "Their hash is another one"),
        (many, "more than 1000 files"),
        (bomb, "larger than the index says"),
        (lying, "larger than the index says|can't be read|Its size isn't"),
        (slow, "unusual way"),
        (unlabelled, "isn't from the commit"),
    ],
)
def test_a_trap_is_refused_and_leaves_nothing(
    shop: Shop, home: Path, change: Change, says: str
) -> None:
    before = set(home.iterdir()) | {home / "index.json"}
    shop.add(change=change)
    done = ropaca("pull", TOWEL, "--yes")
    assert done.exit_code == 6, done.output
    assert "was refused" in done.output
    assert any(each in done.output for each in says.split("|")), done.output
    assert set(home.iterdir()) <= before
    assert installed(home) == []


def test_an_altered_file_and_a_download_without_end(shop: Shop, home: Path) -> None:
    entry = shop.add()
    page = f"/priya/fold-towel/{entry['commit']}"
    files = folder()
    files["skill.py"] = files["skill.py"].replace(b"wave", b"evil", 1)
    broken = shop.pages[page][:-3000]
    for data, says in (
        (archive(files, entry["commit"]), "Their hash is another one"),
        (b"not an archive", "can't be read"),
        (broken, "can't be read"),
        (bytes(entry["bytes"] + installing.AROUND + 1), "larger than it should be"),
    ):
        shop.pages[page] = data
        done = ropaca("pull", TOWEL, "--yes")
        assert done.exit_code == 6
        assert says in done.output
        assert installed(home) == []


@pytest.mark.parametrize(
    "wrong",
    [
        {"description": "Fold a towel. We have tested it on real arms."},
        {"license": "MIT-0"},
        {"requires": {"min_joints": 2}},
        {"tags": ["beginner", "cloth"]},
        {"version": "1.0.0"},
    ],
)
def test_the_index_has_to_say_the_same_as_the_skill(
    shop: Shop, home: Path, wrong: dict[str, Any]
) -> None:
    files = folder(version="0.9.0") if "version" in wrong else folder()
    shop.add(files=files, says=wrong)
    done = ropaca("pull", TOWEL, "--yes")
    assert done.exit_code == 6
    assert "says something else than the index" in done.output
    assert installed(home) == []


@pytest.mark.parametrize("nested", [b"[" * 100_000, b"x = " + b"(" * 5000 + b")" * 5000])
def test_files_that_break_a_parser_are_refused(shop: Shop, home: Path, nested: bytes) -> None:
    good = folder()
    files = good | {"skill.yaml" if nested.startswith(b"[") else "skill.py": nested}
    known = described(TOWEL, good)
    hashes = {name: sha256(content).hexdigest() for name, content in files.items()}
    known |= {"sha256": library.combined(hashes), "bytes": sum(map(len, files.values()))}
    shop.write(known)
    shop.publish()
    shop.pages[f"/priya/fold-towel/{known['commit']}"] = archive(files, known["commit"])
    done = ropaca("pull", TOWEL, "--yes")
    assert done.exit_code == 6, done.output
    assert "was refused" in done.output
    assert installed(home) == []


def test_a_pull_that_is_cut_short_leaves_the_version_before(
    shop: Shop, home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    shop.add()
    ropaca("pull", TOWEL, "--yes")
    before = installed(home)
    shop.add(version="1.1.0")

    def interrupted(*_: object) -> None:
        raise KeyboardInterrupt

    with monkeypatch.context() as patch:
        patch.setattr(Path, "rename", interrupted)
        done = ropaca("pull", TOWEL, "--yes")
        assert done.exit_code == 130
        assert "completely or not at all" in done.output
    assert installed(home) == before
    # The same if the power goes out, at the two worst moments.
    for moment in ("Path.rename = lambda *_: os._exit(9)", "folders.write = die"):
        code = f"""
import os, sys
from pathlib import Path
from ropaca import cli, folders, installing
installing.ARCHIVE = {installing.ARCHIVE!r}
write = folders.write
def die(file, text):
    os._exit(9) if file.parent.name == "priya" else write(file, text)
{moment}
cli.main()
"""
        ended = subprocess.run([sys.executable, "-c", code, "pull", TOWEL, "--yes"])
        assert ended.returncode == 9
        assert library.skill(TOWEL)[1].version == "1.0.0"
        assert len(installed(home)) == 3  # what is left over isn't an installed skill
    assert ropaca("pull", TOWEL, "--yes").exit_code == 0
    assert library.skill(TOWEL)[1].version == "1.1.0"
    assert len(installed(home)) == 2


def test_two_pulls_at_the_same_time(shop: Shop, home: Path) -> None:
    """Whoever ends first tidies up, and the other one has only written half of what it needs."""
    shop.add()
    shop.add("priya/wipe")
    code = f"""
import time
from ropaca import cli, folders, installing
installing.ARCHIVE = {installing.ARCHIVE!r}
write = folders.write
def slowly(file, text):
    if file.parent.name == "priya":
        print("now", flush=True)
        time.sleep(2)
    write(file, text)
folders.write = slowly
cli.main()
"""
    command = [sys.executable, "-c", code, "pull", TOWEL, "--yes"]
    with subprocess.Popen(command, stdout=subprocess.PIPE, text=True) as slow:
        assert slow.stdout
        assert slow.stdout.readline() == "now\n"
        assert ropaca("pull", "priya/wipe", "--yes").exit_code == 0
        assert slow.wait() == 0
    for name in (TOWEL, "priya/wipe"):
        assert library.skill(name)


# --- Getting the index ---


def test_the_index_is_only_downloaded_when_it_has_changed(shop: Shop) -> None:
    shop.add()
    first = registry.refresh()
    assert registry.refresh() == first
    (_, once), (_, again) = shop.asked
    assert once["If-None-Match"] is None
    assert again["If-None-Match"]
    # Nothing about whoever asks.
    assert {key.lower() for key in again} <= {
        "accept-encoding", "connection", "host", "if-none-match", "user-agent",
    }  # fmt: skip
    assert again["User-Agent"] == "ropaca"
    shop.add(version="1.1.0")
    newest = registry.refresh().newest(TOWEL)
    assert newest
    assert newest.version == "1.1.0"


def test_a_shared_skill_can_be_looked_at_before_it_is_installed(shop: Shop, home: Path) -> None:
    shop.add()
    done = ropaca("show", TOWEL)
    assert done.exit_code == 0, done.output
    for part in ("Made by   priya on GitHub", "Fold a towel", "At least 3 joints", "--times: "):
        assert part in done.output
    assert not library.receipt(TOWEL).exists()
    assert json.loads(ropaca("show", TOWEL, "--json").output)["license"] == "Apache-2.0"
    shop.revoke({"name": TOWEL, "reason": "It deletes files."})
    done = ropaca("show", TOWEL)
    assert done.exit_code == 6
    assert "It deletes files." in done.output


def test_an_older_list_does_not_allow_what_was_revoked(shop: Shop) -> None:
    shop.add()
    before = shop.pages["/index"]
    ropaca("pull", TOWEL, "--yes")
    shop.revoke({"name": TOWEL, "versions": ["1.0.0"], "reason": "It deletes files."})
    registry.refresh()
    for older in (before, b'{"schema_version": 1, "skills": [], "revoked": []}'):
        shop.pages["/index"] = older
        registry.refresh()
        registry.refresh()  # and it stays that way
        assert ropaca("check", TOWEL).exit_code == 6
        done = ropaca("pull", TOWEL, "--yes")
        assert done.exit_code == 6
        assert "It deletes files." in done.output


def test_people_hear_that_the_list_is_very_old(shop: Shop, home: Path) -> None:
    shop.add()
    ropaca("pull", TOWEL, "--yes")
    assert "couldn't be downloaded" not in ropaca("check", TOWEL).output
    last = registry.copy()
    assert last
    old = last.model_copy(update={"checked": last.checked - timedelta(days=31)})
    (home / "index.json").write_text(old.model_dump_json(exclude_defaults=True))
    shop.pages.pop("/index")
    registry.look_again.cache_clear()
    done = ropaca("run", TOWEL, "--sim", "--headless")
    assert done.exit_code == 0
    assert "couldn't be downloaded since" in done.output


def test_a_strangers_skill_does_not_get_passwords(
    shop: Shop, monkeypatch: pytest.MonkeyPatch
) -> None:
    files = folder()
    files["skill.py"] += (
        b"\nimport os\nassert [n for n in os.environ if n[:3] == 'MY_'] == ['MY_HOME']\n"
    )
    shop.add(files=files)
    ropaca("pull", TOWEL, "--yes")
    monkeypatch.setenv("MY_TOKEN", "1")
    monkeypatch.setenv("MY_api_key", "1")
    monkeypatch.setenv("MY_HOME", "1")
    done = ropaca("run", TOWEL, "--sim", "--headless")
    assert done.exit_code == 0, done.output


def test_without_a_connection_the_last_copy_is_used(shop: Shop) -> None:
    good = shop.add()
    shop.pages["/bad"] = b'{"schema_version": 2}'
    shop.pages.pop("/index")
    done = ropaca("search")
    assert done.exit_code == 6
    assert "can't be downloaded" in done.output
    shop.publish()
    ropaca("search")
    shop.pages.pop("/index")
    shop.pages.pop(f"/priya/fold-towel/{good['commit']}")
    done = ropaca("search", "towel")
    assert done.exit_code == 0
    assert "So this is how it was on" in done.output
    assert TOWEL in done.output
    done = ropaca("pull", TOWEL, "--yes")
    assert done.exit_code == 6
    assert "couldn't be installed" in done.output


def test_a_copy_of_another_list_is_not_taken_for_this_one(
    shop: Shop, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Someone has tried another list for once."""
    shop.add()
    ropaca("pull", TOWEL, "--yes")
    shop.revoke({"name": TOWEL, "reason": "It deletes files."})
    shop.pages["/usual"] = shop.pages["/index"]
    monkeypatch.setenv("ROPACA_INDEX", f"{shop.address}/usual")
    registry.look_again.cache_clear()
    assert ropaca("run", TOWEL, "--sim").exit_code == 6  # it looks there at once
    monkeypatch.setenv("ROPACA_INDEX", f"{shop.address}/nowhere")
    done = ropaca("search")
    assert done.exit_code == 6
    assert "So this is how it was on" not in done.output


def test_an_index_can_be_a_file(shop: Shop, home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    shop.add()
    (home / "v1.json").write_bytes(shop.pages["/index"])
    monkeypatch.setenv("ROPACA_INDEX", str(home / "v1.json"))
    assert registry.refresh().newest(TOWEL)
    assert "ROPACA_INDEX" in ropaca("doctor", "--config").output


def test_unsafe_addresses_are_refused(shop: Shop) -> None:
    for address in ("http://example.com/", "file:///etc/passwd", "http://127.0.0.1.evil.com/"):
        with pytest.raises(OSError, match="https"):
            registry.download(address, 10)
    shop.pages["/plain"] = b"x"
    shop.moved["/moved"] = shop.address.replace("127.0.0.1", "localhost") + "/plain"
    with pytest.raises(OSError, match="isn't safe"):
        registry.download(f"{shop.address}/moved", 10)
    # Also if that one leads back to a safe one, because on the way someone could change where.
    shop.moved["/plain"] = f"{shop.address}/end"
    shop.pages["/end"] = b"x"
    with pytest.raises(OSError, match="isn't safe"):
        registry.download(f"{shop.address}/moved", 10)
    assert "/end" not in [path for path, _ in shop.asked]


def test_a_connection_that_hangs_does_not_hold_up_a_run(
    shop: Shop, monkeypatch: pytest.MonkeyPatch
) -> None:
    over = threading.Event()
    monkeypatch.setattr(registry, "QUICK", 0.05)
    monkeypatch.setattr(registry, "refresh", lambda: over.wait(30))
    registry.look_again()
    over.set()
