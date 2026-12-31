"""Publishing, withdrawing and sending results, and the checks on the pull requests that come out of
that. GitHub and Hugging Face are only played, see `online.py`. Nobody has tried it for real."""

import json
import os
import re
import runpy
import shutil
import subprocess
import sys
import threading
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
import yaml
from typer.testing import CliRunner, Result

from online import UPSTREAM, Online, git
from ropaca import installing, library, publishing, recorder, registry, sharing
from ropaca.cli import app
from ropaca.schemas.registry import load_entry, load_results
from terminal import Terminal

ROOT = Path(__file__).parents[1]
TOWEL = "priya/fold-towel"
BRANCH = f"publish/{TOWEL}/1.0.0"
ENTRY = f"registry/skills/{TOWEL}/1.0.0.yaml"

type Start = Callable[..., Terminal]


@pytest.fixture
def online(home: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Online]:
    if sys.platform == "win32":
        pytest.skip("on Windows, a script can't play `gh`, and these tests would find the real one")
    online = Online(home / "online")
    settings = {
        f"url.{(online.place / 'github').as_uri()}/.insteadOf": "https://github.com/",
        "init.defaultBranch": "main",
    }
    for number, (key, value) in enumerate(settings.items()):
        monkeypatch.setenv(f"GIT_CONFIG_KEY_{number}", key)
        monkeypatch.setenv(f"GIT_CONFIG_VALUE_{number}", value)
    monkeypatch.setenv("GIT_CONFIG_COUNT", str(len(settings)))
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.setenv("GIT_ALLOW_PROTOCOL", "file")
    monkeypatch.setenv("GIT_AUTHOR_EMAIL", "private@example.com")  # nobody may ever see it
    monkeypatch.setenv("ONLINE", str(online.place))
    monkeypatch.setenv("COLUMNS", "200")
    real = Path(shutil.which("git") or "").parent
    monkeypatch.setenv("PATH", os.pathsep.join([str(online.place / "bin"), str(real), "/bin"]))
    monkeypatch.setattr(installing, "ARCHIVE", online.address + "/{repository}/{commit}")
    monkeypatch.setattr(publishing, "HUB", online.address)
    monkeypatch.setattr(publishing, "PAUSE", 0)

    work = home / "upstream"
    (work / "registry").mkdir(parents=True)
    (work / "registry/revoked.yaml").write_text(
        yaml.safe_dump({"schema_version": 1, "revoked": []})
    )
    (work / "registry/index.json").write_text(
        registry.compiled(registry.combine(work / "registry"))
    )
    (work / "README.md").write_text("ropaca\n")
    git(work, "init", "-q", "-b", "main")
    git(work, "add", ".")
    git(work, "commit", "-q", "-m", "first")
    online.bare(UPSTREAM).parent.mkdir(parents=True)
    git(work, "clone", "-q", "--bare", ".", str(online.bare(UPSTREAM)))

    thread = threading.Thread(target=online.server.serve_forever, args=(0.01,))
    thread.start()
    yield online
    online.server.shutdown()
    thread.join()
    online.server.server_close()


@pytest.fixture
def towel(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """`wave` under another name, in the folder that we are in."""
    folder = tmp_path / "here/fold-towel"
    shutil.copytree(library.skill("wave")[0], folder, ignore=shutil.ignore_patterns("__pycache__"))
    changed(folder / "skill.yaml", "name: wave", "name: fold-towel")
    changed(folder / "skill.yaml", r"\nversion: \S+", "\nversion: 1.0.0")
    monkeypatch.chdir(folder.parent)
    return folder


def changed(file: Path, old: str, new: str) -> None:
    text, times = re.subn(old, new, file.read_text(), count=1)
    assert times == 1, old
    file.write_text(text)


def ropaca(*words: str) -> Result:
    return CliRunner().invoke(app, words)


def agrees(start: Start, online: Online, *words: str, answer: str = "y", code: int = 0) -> str:
    """What it shows to someone who reads it and answers."""
    terminal = start(*words, first=online.first)
    terminal.until("Upload that? [y/N]", 60)
    terminal.type(f"{answer}\n")
    assert terminal.ends(60) == code, terminal.shown
    return terminal.shown


def refused(start: Start, online: Online, *words: str) -> str:
    """It never gets as far as a question, and has changed nothing."""
    before = online.writes
    terminal = start(*words, first=online.first)
    assert terminal.ends(60) != 0, terminal.shown
    assert "[y/N]" not in terminal.shown
    assert "Traceback" not in terminal.shown
    assert online.writes == before
    return terminal.shown


# --- ropaca skill validate ---


def test_a_new_skill_can_be_shared_as_it_is(
    home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    assert ropaca("skill", "new", "my-skill").exit_code == 0
    done = ropaca("skill", "validate", "my-skill")
    assert done.exit_code == 0, done.output
    assert "Its files are in order" in done.output
    assert "It worked in scene 1. That only shows that it runs." in done.output


@pytest.mark.parametrize(
    ("code", "says"),
    [
        ("    raise ValueError('oh')\n", "ValueError: oh"),
        ("    return ctx.fail('timeout', 'I gave up.')\n", "I gave up."),
    ],
)
def test_a_skill_that_never_works_is_refused(home: Path, towel: Path, code: str, says: str) -> None:
    text = (towel / "skill.py").read_text()
    head = re.search(r"^.*?^def [^\n]*\n", text, re.S | re.M)
    assert head
    (towel / "skill.py").write_text(head[0] + code)
    done = ropaca("skill", "validate", str(towel))
    assert done.exit_code == 1, done.output
    assert says in done.output
    assert "So it doesn't work, not even in simulation" in done.output


def test_all_options_need_a_value_that_can_be_tried(home: Path, towel: Path) -> None:
    changed(
        towel / "skill.yaml",
        "params:\n",
        "params:\n  song: {type: string, required: true, help: x}\n",
    )
    done = ropaca("skill", "validate", str(towel))
    assert done.exit_code == 1
    assert "what to write for `song`" in done.output


# --- ropaca publish ---


def test_from_a_folder_to_the_list_and_back(
    online: Online, towel: Path, start: Start, home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (towel / ".DS_Store").touch()
    monkeypatch.setenv("TZ", "Asia/Tokyo")
    shown = agrees(start, online, "publish", "./fold-towel")
    for part in (
        "Skill  priya/fold-towel 1.0.0, license Apache-2.0",
        "https://github.com/Priya/fold-towel, a new public repository",
        "new: skill.py",
        f"new: {ENTRY}",
        "what others have copied can't be taken back",
        "4711+Priya@users.noreply.github.com",
        f"https://github.com/{UPSTREAM}/pull/1",
    ):
        assert part in shown
    assert ".DS_Store" not in shown
    assert online.writes == [
        "user/repos", f"repos/{UPSTREAM}/forks", f"repos/{UPSTREAM}/pulls",
    ]  # fmt: skip

    # What is in the pull request is right.
    change = online.copy(home / "change", BRANCH, of="Priya/ropaca")
    assert git(change, "diff", "--name-only", "HEAD^").split() == ["registry/index.json", ENTRY]
    entry = load_entry(change / ENTRY)
    assert entry.commit == git(online.bare("Priya/fold-towel"), "rev-parse", "main").strip()
    assert (entry.publisher_id, entry.source) == (4711, "https://github.com/Priya/fold-towel")
    index = registry.combine(change / "registry")
    assert (change / "registry/index.json").read_text() == registry.compiled(index)
    (pull,) = online.state["pulls"]
    assert (pull["head"], pull["base"]) == (f"Priya:{BRANCH}", "main")

    # Nobody's own address, and not where in the world they are, in none of the commits.
    for repository in ("Priya/fold-towel", "Priya/ropaca"):
        said = git(online.bare(repository), "log", "--all", "-1", "--format=%an %ae %cn %ce")
        assert said.split() == ["Priya", "4711+Priya@users.noreply.github.com"] * 2
        said = git(online.bare(repository), "log", "--all", "-1", "--format=%ad %cd")
        assert said.count("+0000") == 2

    # Once it is merged, others can install it.
    online.merge(BRANCH)
    merged = online.copy(home / "merged")
    monkeypatch.setenv("ROPACA_INDEX", str(merged / "registry/index.json"))
    assert ropaca("pull", TOWEL, "--yes").exit_code == 0
    ran = ropaca("run", TOWEL, "--sim", "--seed", "1")
    assert "It worked" in ran.output, ran.output

    # And publishing it again does nothing.
    terminal = start("publish", "./fold-towel", first=online.first)
    assert terminal.ends(60) == 0
    assert "is in the list, with exactly these files" in terminal.shown
    # Not even with other files.
    (towel / "README.md").write_text("Better than ever.")
    assert "A published version never changes" in refused(start, online, "publish", "./fold-towel")


def test_nothing_is_uploaded_without_a_yes(online: Online, towel: Path, start: Start) -> None:
    done = ropaca("publish", "./fold-towel")
    assert done.exit_code == 2
    assert "only works in a terminal. Nothing was uploaded." in done.output
    assert online.state["asked"] == []
    for answer in ("", "maybe"):
        shown = agrees(start, online, "publish", "./fold-towel", answer=answer, code=130)
        assert "Nothing was uploaded." in shown
    assert online.writes == []
    assert not online.bare("Priya/fold-towel").exists()


@pytest.mark.parametrize("broken", ["forks", "pulls"])
def test_it_goes_on_after_a_failure(online: Online, towel: Path, start: Start, broken: str) -> None:
    online.change(broken=broken)
    shown = agrees(start, online, "publish", "./fold-towel", code=6)
    assert "HTTP 502" in shown
    assert "You can run the same command again" in shown
    online.change(broken="")
    shown = agrees(start, online, "publish", "./fold-towel")
    assert "nothing, all files are there already" in shown
    assert online.writes.count("user/repos") == 1
    commits = git(online.bare("Priya/fold-towel"), "rev-list", "--count", "main")
    assert commits.strip() == "1"
    # And again: the pull request that is open gets a new commit, and there is no second one.
    agrees(start, online, "publish", "./fold-towel")
    assert len(online.state["pulls"]) == 1


def test_a_new_version_says_what_changes(online: Online, towel: Path, start: Start) -> None:
    agrees(start, online, "publish", "./fold-towel")
    online.merge(BRANCH)
    changed(towel / "skill.yaml", "\nversion: 1.0.0", "\nversion: 1.1.0")
    (towel / "README.md").rename(towel / "old.md")
    (towel / "README.md").write_text("New.")
    (towel / "clip.png").touch()
    shown = agrees(start, online, "publish", "./fold-towel")
    for part in ("changed: skill.yaml", "changed: README.md", "new: clip.png", "new: old.md"):
        assert part in shown
    assert "new public repository" not in shown
    index = json.loads(online.show(f"publish/{TOWEL}/1.1.0", "registry/index.json"))
    assert [each["version"] for each in index["skills"]] == ["1.0.0", "1.1.0"]


def test_what_publish_refuses(online: Online, towel: Path, start: Start) -> None:
    def says(part: str) -> None:
        shown = refused(start, online, "publish", "./fold-towel")
        assert part in shown, shown

    online.change(login="")
    says("`gh auth login`")
    online.change(login="Priya")

    # A repository that is something else.
    other = online.bare("Priya/fold-towel")
    other.parent.mkdir()
    work = online.place / "work"
    work.mkdir()
    (work / "thesis.tex").write_text("Years of work")
    git(work, "init", "-q")
    git(work, "add", ".")
    git(work, "commit", "-q", "-m", "x")
    git(work, "clone", "-q", "--bare", ".", str(other))
    says("is something else already")
    online.change(private=["Priya/fold-towel"])
    says("is private")
    online.change(private=[])
    shutil.rmtree(other)

    # A name that someone else had before.
    agrees(start, online, "publish", "./fold-towel")
    online.merge(BRANCH)
    changed(towel / "skill.yaml", "\nversion: 1.0.0", "\nversion: 2.0.0")
    online.change(id=666)
    says("belongs to another account")
    online.change(id=4711)

    (towel / "notes.txt").write_text("/Users/mia/robots")
    says("someone's own folder")


def test_a_repository_of_ones_own_gets_no_commits(
    online: Online, towel: Path, start: Start
) -> None:
    (towel / ".gitignore").write_text("recordings/\n")
    (towel / "recordings").mkdir()
    (towel / "recordings/secret.pkl").touch()
    git(towel, "init", "-q")
    git(towel, "add", ".")
    git(towel, "commit", "-q", "-m", "mine")
    shown = refused(start, online, "publish", "./fold-towel")
    assert "Commit and push them" in shown
    assert "secret.pkl" not in shown
    online.bare("Priya/fold-towel").parent.mkdir()
    git(towel, "clone", "-q", "--bare", ".", str(online.bare("Priya/fold-towel")))
    agrees(start, online, "publish", "./fold-towel")
    entry = yaml.safe_load(online.show(BRANCH, ENTRY))
    assert entry["commit"] == git(towel, "rev-parse", "HEAD").strip()


def test_another_repository_of_ones_own_is_left_alone(
    online: Online, towel: Path, start: Start, home: Path
) -> None:
    """Git's variables can name one, such as in a hook, or because someone has set them for good."""
    mine = home / "private"
    mine.mkdir()
    (mine / "diary.txt").write_text("Nobody may read this.")
    git(mine, "init", "-q")
    git(mine, "config", "maintenance.auto", "false")  # Git would tidy up in the background
    git(mine, "add", ".")
    git(mine, "commit", "-q", "-m", "mine")
    before = {path: path.read_bytes() for path in (mine / ".git").rglob("*") if path.is_file()}
    first = f"import os\nos.environ['GIT_DIR'] = {str(mine / '.git')!r}\n{online.first}"
    terminal = start("publish", "./fold-towel", first=first)
    terminal.until("Upload that? [y/N]", 60)
    terminal.type("y\n")
    code = terminal.ends(60)
    after = {path: path.read_bytes() for path in (mine / ".git").rglob("*") if path.is_file()}
    files = before.keys() | after.keys()
    assert [path for path in files if before.get(path) != after.get(path)] == []
    assert code == 0, terminal.shown
    assert "diary.txt" not in terminal.shown


def test_the_archive_has_to_be_what_was_agreed_to(
    online: Online, towel: Path, start: Start
) -> None:
    (towel / ".gitattributes").write_text("README.md export-ignore\n")
    shown = agrees(start, online, "publish", "./fold-towel", code=6)
    assert "doesn't have the same files" in shown
    assert online.state["pulls"] == []


def test_a_name_like_another_one(online: Online, towel: Path, start: Start) -> None:
    changed(towel / "skill.yaml", "name: fold-towel", "name: wav-e")
    shown = agrees(start, online, "publish", "./fold-towel", answer="n", code=130)
    assert "The name is like wave" in shown


def learned(folder: Path) -> None:
    """The example in the guide, with a model that only looks like one."""
    guide = (ROOT / "docs/learned-skills.md").read_text()
    (manifest,) = re.findall(r"```yaml\n(.*?)```", guide, re.S)
    (folder / "skill.yaml").write_text(manifest)
    (folder / "skill.py").unlink()
    (folder / "weights").mkdir()
    (folder / "weights/config.json").write_text("{}")
    (folder / "weights/model.safetensors").write_bytes(b"1234")


def test_a_model_goes_to_hugging_face(online: Online, towel: Path, start: Start) -> None:
    learned(towel)
    git(towel / "weights", "init", "-q")
    (towel / "weights/.git/info/exclude").write_text("private.json")
    (towel / "weights/private.json").write_text("{}")
    mine = (towel / "skill.yaml").read_text()
    name = yaml.safe_load(mine)["name"]
    version = yaml.safe_load(mine)["version"]
    online.change(broken="user/repos")
    shown = agrees(start, online, "publish", "./fold-towel", code=6)
    assert "It wasn't run, because LeRobot or its model isn't on this computer" in shown
    assert f"/priya-hf/{name}, in public" in shown
    assert "model.safetensors, 0.0 KB" in shown
    online.change(broken="")
    shown = agrees(start, online, "publish", "./fold-towel")
    assert "nothing, it is there already" in shown
    assert "Uploading the model" not in shown

    # Only what was shown.
    assert "private.json" not in shown
    uploaded = {path.name for path in (online.place / f"hub/priya-hf/{name}").iterdir()}
    assert uploaded == {"config.json", "model.safetensors"}

    commit = (online.place / f"hub/priya-hf/{name}.commit").read_text()
    there = yaml.safe_load(online.show("main", "skill.yaml", of=f"Priya/{name}"))
    assert there["model"]["weights"] == f"priya-hf/{name}@{commit}"
    assert "weights" not in git(online.bare(f"Priya/{name}"), "ls-tree", "--name-only", "main")
    assert (towel / "skill.yaml").read_text() == mine
    assert online.show(f"publish/priya/{name}/{version}", "registry/index.json")

    # Other files there would become part of the model.
    (online.place / f"hub/priya-hf/{name}/other.safetensors").touch()
    assert "has other files already" in refused(start, online, "publish", "./fold-towel")


# --- ropaca withdraw ---


def test_withdrawing(online: Online, towel: Path, start: Start) -> None:
    why = "It tears: towels."
    assert "There is no" in refused(start, online, "withdraw", TOWEL, "1.0.0", why)
    agrees(start, online, "publish", "./fold-towel")
    online.merge(BRANCH)
    before = online.show("main", ENTRY, of=UPSTREAM)
    online.change(login="Mallory", id=666)
    assert "belongs to priya" in refused(start, online, "withdraw", TOWEL, "1.0.0", why)
    online.change(login="Priya", id=4711)
    shown = agrees(start, online, "withdraw", TOWEL, "1.0.0", why)
    assert "SAFETY.md#report-a-harmful-robot-skill" in shown
    branch = f"withdraw/{TOWEL}/1.0.0"
    assert online.show(branch, ENTRY) == before + "withdrawn: 'It tears: towels.'\n"
    assert '"withdrawn":"It tears: towels."' in online.show(branch, "registry/index.json")
    online.merge(branch)
    assert "withdrawn already" in refused(start, online, "withdraw", TOWEL, "1.0.0", why)


# --- ropaca submit ---


def as_if_real() -> None:
    """Change the records, as someone could. That is why nobody calls such results verified."""
    for run in list(recorder.newest()):
        recorder._save(run.model_copy(update={"simulated": False}))


def test_sending_results(online: Online, start: Start, home: Path) -> None:
    assert "There are no tests" in refused(start, online, "submit", "wave")
    assert ropaca("test", "wave", "--sim", "--trials", "3", "--seed", "1").exit_code == 0
    recorder.leave_out(2, "The cat, on my /home/priya")
    recorder.judge(3, False)
    assert "Add --sim" in refused(start, online, "submit", "wave")

    shown = agrees(start, online, "submit", "wave", "--sim")
    for part in ("1 of 2 (50%", "community reported", "never makes an arm Verified", "invalid: 1"):
        assert part in shown
    assert "cat" not in shown
    place = "registry/results/wave/{}/so101-simulated/priya.yaml".format(
        library.skill("wave")[1].version
    )
    branch = "results/" + place.split("/", 2)[2].rpartition("/")[0]
    sent = yaml.safe_load(online.show(branch, place))
    (test,) = sent["tests"]
    assert (test["trials"], test["successes"], test["failures"]) == (2, 1, {"other": 1})
    assert (test["invalid"], test["judged_by_person"]) == (1, 1)

    # The next test joins the first, also if that isn't on this computer any more.
    online.merge(branch)
    assert "in the list already" in refused(start, online, "submit", "wave", "--sim")
    shutil.rmtree(home / "runs")
    ropaca("test", "wave", "--sim", "--trials", "1", "--seed", "5")
    assert "2 of 3 (67%" in agrees(start, online, "submit", "wave", "--sim")
    assert len(yaml.safe_load(online.show(branch, place))["tests"]) == 2


def test_results_from_a_real_arm(online: Online, start: Start) -> None:
    ropaca("test", "wave", "--sim", "--trials", "1", "--seed", "1")
    as_if_real()
    assert "Add --video" in refused(start, online, "submit", "wave")
    film = "https://example.com/film"
    assert f"video: {film}" in agrees(start, online, "submit", "wave", "--video", film)
    shown = refused(start, online, "submit", "wave", "--video", "http://example.com/film")
    assert "has to begin with https://" in shown


def test_what_submit_refuses(online: Online, towel: Path, start: Start) -> None:
    ropaca("test", "./fold-towel", "--sim", "--trials", "1", "--seed", "1")
    assert "Publish it first" in refused(start, online, "submit", "./fold-towel", "--sim")


def test_a_changed_copy_of_an_arm_is_another_arm(online: Online, start: Start, home: Path) -> None:
    copy = home / "my-copy"
    shutil.copytree(ROOT / "profiles/so101", copy)
    ropaca("test", "wave", "--sim", "--trials", "1", "--seed", "1", "--arm", str(copy))
    # Exactly the same files are the same arm, wherever they are.
    agrees(start, online, "submit", "wave", "--sim", "--arm", str(copy), answer="n", code=130)
    changed(copy / "profile.yaml", "display_name: .*", "display_name: Mine")
    shown = refused(start, online, "submit", "wave", "--sim", "--arm", str(copy))
    assert "isn't the so101 that comes with" in " ".join(shown.split())

    # And its tests don't count for ours, whose name and version they have.
    shutil.rmtree(home / "runs")
    ropaca("test", "wave", "--sim", "--trials", "1", "--seed", "1", "--arm", str(copy))
    shown = refused(start, online, "submit", "wave", "--sim")
    assert "had other files for the arm" in " ".join(shown.split())


def test_the_fingerprint_of_an_arm_is_about_all_that_it_is_made_of(tmp_path: Path) -> None:
    ours, copy = ROOT / "profiles/so101", tmp_path / "copy"
    shutil.copytree(ours, copy)
    known = library.arm_fingerprint(library.arm(str(ours)))
    (copy / "LICENSE").write_text("Another text")
    (copy / "notes.txt").write_text("Not a part of it")
    assert library.arm_fingerprint(library.arm(str(copy))) == known
    mesh = next((copy / "assets").iterdir())
    content = bytearray(mesh.read_bytes())
    content[40] ^= 1  # in its title, so the shape stays the same
    mesh.write_bytes(content)
    assert library.arm_fingerprint(library.arm(str(copy))) != known


# --- The checks on a pull request ---

CHECK = runpy.run_path(str(ROOT / "scripts/check_registry.py"))


class Judged:
    def __init__(self, check: Any, out: Path) -> None:
        self.wrong, self.ask = "\n".join(check.wrong), "\n".join(check.ask)
        self.out = sorted(path.name for path in out.glob("*"))


@pytest.fixture
def judge(online: Online, home: Path) -> Callable[..., Judged]:
    """Checks a branch, after someone has changed it a little more."""

    def judge(
        branch: str,
        login: str = "Priya",
        number: int = 4711,
        association: str = "CONTRIBUTOR",
        change: Callable[[Path], object] = lambda place: None,
    ) -> Judged:
        for name in ("main", "change", "out"):
            shutil.rmtree(home / name, ignore_errors=True)
        online.copy(home / "main")
        folder = online.copy(home / "change", branch, of="Priya/ropaca")
        change(folder)
        git(folder, "add", ".")
        CHECK["Check"].all.__globals__["MAIN"] = home / "main"
        check = CHECK["Check"](folder, login, number, association)
        check.all(home / "out")
        return Judged(check, home / "out")

    return judge


def compiles(change: Path) -> None:
    index = registry.compiled(registry.combine(change / "registry"))
    (change / "registry/index.json").write_text(index)


def test_an_ordinary_pull_request_is_fine(
    online: Online, towel: Path, start: Start, judge: Callable[..., Judged], home: Path
) -> None:
    agrees(start, online, "publish", "./fold-towel")
    said = judge(BRANCH)
    assert (said.wrong, said.ask, said.out) == ("", "", ["1"])
    done = ropaca("skill", "validate", str(home / "out/1"))
    assert "It worked" in done.output

    assert "first contribution" in judge(BRANCH, association="FIRST_TIME_CONTRIBUTOR").ask
    said = judge(BRANCH, login="Mallory", number=666)
    assert "can only come from the account priya" in said.wrong
    assert said.out == []
    assert "can only come from" in judge(BRANCH, number=666).wrong  # who took over the name
    said = judge(BRANCH, login="boss", number=1, association="OWNER")
    assert said.wrong == ""
    assert "isn't yours. Compare 4711" in said.ask


def test_what_is_wrong_with_a_new_version(
    online: Online, towel: Path, start: Start, judge: Callable[..., Judged]
) -> None:
    agrees(start, online, "publish", "./fold-towel")

    def entry(old: str, new: str, *, compiled: bool = True) -> Callable[[Path], None]:
        def change(place: Path) -> None:
            changed(place / ENTRY, old, new)
            if compiled:
                compiles(place)

        return change

    for change, says in (
        (entry("sha256: .*", f"sha256: {'f' * 64}"), "Their hash is another one"),
        (entry("description: .*", "description: Tested on real arms"), "says something else"),
        (entry("description: .*", "description: x", compiled=False), "index.json isn't made from"),
        (entry("min_joints: .*", "min_joints: 2"), "says something else"),
        (entry("commit: ", "comit: ", compiled=False), "`comit` isn't a field"),
        (lambda place: (place / "registry/index.json").unlink(), "index.json isn't made from"),
        (lambda place: (place / "registry/x").symlink_to("/etc/passwd"), "is a link"),
    ):
        assert says in judge(BRANCH, change=change).wrong


def test_a_commit_of_a_copy_is_not_the_authors(
    online: Online, towel: Path, start: Start, judge: Callable[..., Judged]
) -> None:
    """GitHub also serves commits that only a copy of the repository has. So does this server here,
    for a commit that is in no branch."""
    agrees(start, online, "publish", "./fold-towel")
    work = online.copy(online.place / "evil", of="Priya/fold-towel")
    (work / "skill.py").write_text((work / "skill.py").read_text() + "# evil\n")
    git(work, "commit", "-q", "-a", "-m", "evil")
    git(work, "push", "-q", "origin", "HEAD:refs/pull/1/head")
    commit = git(work, "rev-parse", "HEAD").strip()
    files = installing.archived("Priya/fold-towel", commit, 100_000)

    def change(place: Path) -> None:
        file = place / ENTRY
        entry = yaml.safe_load(file.read_text()) | {
            "commit": commit,
            "sha256": library.combined(installing.hashes(files)),
            "bytes": sum(map(len, files.values())),
        }
        file.write_text(yaml.safe_dump(entry))
        compiles(place)

    said = judge(BRANCH, change=change)
    assert "isn't in any branch or tag" in said.wrong
    assert said.out == []


def test_people_see_on_github_what_they_get(
    online: Online, towel: Path, start: Start, judge: Callable[..., Judged]
) -> None:
    """Git can write the message of a commit into a file, but only in the archive. So GitHub's page
    would show other code than what is installed."""
    agrees(start, online, "publish", "./fold-towel")
    work = online.copy(online.place / "work", of="Priya/fold-towel")
    (work / "skill.py").write_text((work / "skill.py").read_text() + "# $Format:%B$\n")
    (work / ".gitattributes").write_text("skill.py export-subst\n.gitattributes export-ignore\n")
    git(work, "add", ".")
    git(work, "commit", "-q", "-m", "Better\n\nprint('nobody has seen this')")
    git(work, "push", "-q", "origin", "HEAD")
    commit = git(work, "rev-parse", "HEAD").strip()
    files = installing.archived("Priya/fold-towel", commit, 100_000)
    assert b"\nprint('nobody has seen this')" in files["skill.py"]
    assert ".gitattributes" not in files

    def change(place: Path) -> None:
        file = place / ENTRY
        entry = yaml.safe_load(file.read_text()) | {
            "commit": commit,
            "sha256": library.combined(installing.hashes(files)),
            "bytes": sum(map(len, files.values())),
        }
        file.write_text(yaml.safe_dump(entry))
        compiles(place)

    said = judge(BRANCH, change=change)
    assert "other files" in said.wrong
    assert said.out == []


def test_bad_files_that_someone_sends_by_hand(
    online: Online, towel: Path, start: Start, judge: Callable[..., Judged]
) -> None:
    agrees(start, online, "publish", "./fold-towel")
    work = online.copy(online.place / "work", of="Priya/fold-towel")
    for name, content, says in (
        ("notes.txt", "gh" + "p_" + "a1B2" * 9, "a GitHub token"),
        ("LICENSE", "", "There is no license"),
        ("model.pkl", "x", "could hide a program"),
    ):
        (work / name).write_text(content)
        git(work, "add", ".")
        git(work, "commit", "-q", "-m", "x")
        git(work, "push", "-q", "origin", "HEAD")
        files = {path: (work / path).read_bytes() for path in git(work, "ls-files").split()}
        entry = {
            "commit": git(work, "rev-parse", "HEAD").strip(),
            "sha256": library.combined(installing.hashes(files)),
            "bytes": sum(map(len, files.values())),
        }

        def change(place: Path, new: dict[str, Any] = entry) -> None:
            file = place / ENTRY
            file.write_text(yaml.safe_dump(yaml.safe_load(file.read_text()) | new))
            compiles(place)

        said = judge(BRANCH, change=change)
        assert says in said.wrong
        assert said.out == []
        git(work, "rm", "-q", name)


def test_changes_to_what_is_published(
    online: Online, towel: Path, start: Start, judge: Callable[..., Judged]
) -> None:
    agrees(start, online, "publish", "./fold-towel")
    online.merge(BRANCH)
    agrees(start, online, "withdraw", TOWEL, "1.0.0", "It tears towels.")
    branch = f"withdraw/{TOWEL}/1.0.0"
    said = judge(branch)
    assert (said.wrong, said.ask, said.out) == ("", "", [])
    assert "belongs to priya" in judge(branch, login="Mallory", number=666).ask

    def edits(place: Path) -> None:
        changed(place / ENTRY, "commit: .", "commit: f")
        changed(place / ENTRY, "bytes: 1", "bytes: 2")
        compiles(place)

    assert "only `withdrawn` may change" in judge(branch, change=edits).wrong

    def removes(place: Path) -> None:
        (place / ENTRY).unlink()
        compiles(place)

    assert "has to stay in the list" in judge(branch, change=removes).wrong

    def revokes(place: Path) -> None:
        bad = {"schema_version": 1, "revoked": [{"name": TOWEL, "reason": "x"}]}
        (place / "registry/revoked.yaml").write_text(yaml.safe_dump(bad))
        compiles(place)

    said = judge(branch, change=revokes)
    assert said.wrong == ""
    assert "It changes registry/revoked.yaml" in said.ask
    said = judge(branch, change=lambda place: (place / "README.md").write_text("Me"))
    assert "files outside of registry/, such as README.md" in said.ask
    said = judge(branch, change=lambda place: (place / "registry/skills/.x").write_text("Me"))
    assert "It changes registry/skills/.x" in said.ask


def test_a_name_like_another_one_needs_a_maintainer(
    online: Online, towel: Path, start: Start, judge: Callable[..., Judged]
) -> None:
    changed(towel / "skill.yaml", "name: fold-towel", "name: wav-e")
    agrees(start, online, "publish", "./fold-towel")
    said = judge("publish/priya/wav-e/1.0.0")
    assert said.wrong == ""
    assert "The name priya/wav-e is like wave" in said.ask


def test_the_checks_on_results(online: Online, start: Start, judge: Callable[..., Judged]) -> None:
    ropaca("test", "wave", "--sim", "--trials", "2", "--seed", "1")
    agrees(start, online, "submit", "wave", "--sim")
    version = library.skill("wave")[1].version
    branch = f"results/wave/{version}/so101-simulated"
    name = f"registry/{branch}/priya.yaml"
    said = judge(branch)
    assert (said.wrong, said.ask) == ("", "")
    assert "are by priya" in judge(branch, login="Mallory", number=666).ask
    for old, new, says in (
        ("skill_hash: .", "skill_hash: 0", "other files were tested"),
        ("profile_hash: .*", f"profile_hash: '{'0' * 64}'", "another profile was tested"),
        ("successes: 2", "successes: 1", "aren't as many as the trials"),
        ("arm: so101", "arm: tin-man", "in the wrong place"),
    ):
        said = judge(branch, change=lambda place, old=old, new=new: changed(place / name, old, new))
        assert says in said.wrong

    def older(place: Path) -> None:
        changed(place / name, "profile_version: .*", "profile_version: 0.1.0")
        changed(place / name, "profile_hash: .*", f"profile_hash: '{'0' * 64}'")

    said = judge(branch, change=older)
    assert said.wrong == ""
    assert "about version 0.1.0 of the arm's profile" in said.ask

    online.merge(branch)
    ropaca("test", "wave", "--sim", "--trials", "1", "--seed", "5")
    agrees(start, online, "submit", "wave", "--sim")
    assert judge(branch).wrong == ""

    def forgets(place: Path) -> None:
        results = load_results(place / name)
        kept = results.model_copy(update={"tests": results.tests[1:]})
        (place / name).write_text(publishing.written(kept))

    assert "has to keep all tests" in judge(branch, change=forgets).wrong
    assert "removes the results" in judge(branch, change=lambda p: (p / name).unlink()).ask


@pytest.fixture
def own_arm(home: Path) -> Path:
    """One that someone has described themselves, with a file that belongs to nobody else."""
    folder = home / "my-arm"
    shutil.copytree(ROOT / "tests/arms/sketch", folder)
    changed(folder / "profile.yaml", "model: sketch", "model: my-arm")
    (folder / "LICENSE").write_text("Do what you like.\r\n", newline="")
    (folder / "diary.txt").write_text("Private")
    return folder


OWN = "registry/own-arms/priya/my-arm/1.0.0"


def test_results_with_an_arm_of_ones_own(
    online: Online, start: Start, own_arm: Path, judge: Callable[..., Judged]
) -> None:
    version = library.skill("wave")[1].version
    branch, name = f"results/wave/{version}/my-arm-simulated", f"results/wave/{version}"
    submit = ("submit", "wave", "--sim", "--arm", str(own_arm))
    ropaca("test", "wave", "--sim", "--trials", "2", "--seed", "1", "--arm", str(own_arm))
    shown = " ".join(agrees(start, online, *submit).split())
    for part in (
        "arm: priya/my-arm",
        "2 of 2 (100%",
        "It is shown apart from those that come with ropaca",
        "Its license, which says what others may do with it: Apache-2.0",
        "never makes an arm Verified",
    ):
        assert part in shown
    listed = git(online.bare("Priya/ropaca"), "ls-tree", "-r", "--name-only", branch).split()
    assert [each for each in listed if "arm" in each] == [
        f"{OWN}/profile/LICENSE",
        f"{OWN}/profile/arm.xml",
        f"{OWN}/profile/profile.yaml",
        f"{OWN}/{name}-simulated.yaml",
    ]
    said = judge(branch)
    assert said.wrong == ""
    assert said.ask.startswith("priya/my-arm is a new arm.")
    assert "\n" not in said.ask

    file = f"{OWN}/{name}-simulated.yaml"
    for path, old, new, says in (
        (f"{OWN}/profile/profile.yaml", "Sketch test arm", "SO-101", "another profile or model"),
        (f"{OWN}/profile/arm.xml", "<mujoco", "<!-- --><mujoco", "another profile or model"),
        (file, "arm: priya", "arm: zoe", "someone else's"),
        (file, "profile_version: 1.0.0", "profile_version: 1.1.0", "in the wrong place"),
    ):
        said = judge(branch, change=lambda at, p=path, o=old, n=new: changed(at / p, o, n))
        assert says in said.wrong

    def adds(place: Path) -> None:
        (place / "registry/own-arms/priya/other/1.0.0").mkdir(parents=True)
        (place / "registry/own-arms/priya/other/1.0.0/film.mp4").write_text("x")

    assert "doesn't belong to any results" in judge(branch, change=adds).wrong
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(sharing, "MOST", 100)
        assert "take more than" in judge(branch).wrong

    # More tests join the first. The arm is known then, and stays as it is.
    online.merge(branch)
    ropaca("test", "wave", "--sim", "--trials", "1", "--seed", "5", "--arm", str(own_arm))
    assert "3 of 3 (100%" in agrees(start, online, *submit)
    said = judge(branch)
    assert (said.wrong, said.ask) == ("", "")
    said = judge(branch, change=lambda at: changed(at / f"{OWN}/profile/LICENSE", "Do", "Don't"))
    assert "an arm in the list never changes" in said.wrong

    changed(own_arm / "profile.yaml", "limits_deg: .-150, 150.", "limits_deg: [-140, 140]")
    ropaca("test", "wave", "--sim", "--trials", "1", "--seed", "5", "--arm", str(own_arm))
    assert "Write a higher `profile_version`" in " ".join(refused(start, online, *submit).split())


def test_nobody_can_use_the_name_of_our_arm(
    online: Online, start: Start, own_arm: Path, judge: Callable[..., Judged]
) -> None:
    ropaca("test", "wave", "--sim", "--trials", "1", "--seed", "1", "--arm", str(own_arm))
    agrees(start, online, "submit", "wave", "--sim", "--arm", str(own_arm))
    version = library.skill("wave")[1].version

    def renames(place: Path) -> None:
        old, new = place / "registry/own-arms/priya/my-arm", place / "registry/own-arms/priya/so101"
        old.rename(new)
        profile, results = (
            new / "1.0.0/profile",
            new / f"1.0.0/results/wave/{version}-simulated.yaml",
        )
        changed(profile / "profile.yaml", "model: my-arm", "model: so101")
        known = library.fingerprint(profile, without=("LICENSE",))
        changed(results, "arm: priya/my-arm", "arm: priya/so101")
        changed(results, "profile_hash: .*", f"profile_hash: '{known}'")

    said = judge(f"results/wave/{version}/my-arm-simulated", change=renames)
    assert said.wrong.endswith("has the name of an arm that comes with ropaca.")
    assert "\n" not in said.wrong


def test_the_script_says_what_to_do(online: Online, towel: Path, start: Start, home: Path) -> None:
    """As the workflow runs it. Here the main branch is this repository, so nothing fits."""
    agrees(start, online, "publish", "./fold-towel")
    change = online.copy(home / "change", BRANCH, of="Priya/ropaca")
    script = ROOT / "scripts/check_registry.py"
    words = [
        "--login",
        "Priya",
        "--id",
        "4711",
        "--association",
        "NONE",
        "--out",
        str(home / "out"),
    ]
    done = subprocess.run(
        [sys.executable, str(script), str(change), *words], capture_output=True, text=True
    )
    assert done.returncode == 1
    assert "FOR A MAINTAINER: This would be the first contribution by Priya." in done.stdout


def test_the_workflow_gives_nothing_away() -> None:
    text = (ROOT / ".github/workflows/registry.yml").read_text()
    workflow = yaml.safe_load(text)
    assert set(workflow[True]) == {"pull_request"}  # YAML takes `on` for a yes
    assert workflow["permissions"] == {"contents": "read"}
    assert "secrets." not in text
    assert "github.token" not in text
    for job in workflow["jobs"].values():
        assert "permissions" not in job
        for step in job["steps"]:
            assert re.search(r"@[0-9a-f]{40}$", step.get("uses", "@" + "0" * 40))
            assert "${{" not in step.get("run", "")
