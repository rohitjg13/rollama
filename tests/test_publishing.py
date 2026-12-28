"""Publishing, withdrawing and sending results, and the checks on the pull requests that come out of
that. GitHub and Hugging Face are only played, see `online.py`. Nobody has tried it for real."""

import json
import os
import re
import shutil
import threading
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
import yaml
from typer.testing import CliRunner, Result

from online import UPSTREAM, Online, git
from ropaca import installing, library, publishing, recorder, registry
from ropaca.cli import app
from ropaca.schemas.registry import load_entry
from terminal import Terminal

ROOT = Path(__file__).parents[1]
TOWEL = "priya/fold-towel"
BRANCH = f"publish/{TOWEL}/1.0.0"
ENTRY = f"registry/skills/{TOWEL}/1.0.0.yaml"

type Start = Callable[..., Terminal]


@pytest.fixture
def online(home: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Online]:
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

    # Nobody's own address, in none of the commits.
    for repository in ("Priya/fold-towel", "Priya/ropaca"):
        said = git(online.bare(repository), "log", "--all", "-1", "--format=%an %ae %cn %ce")
        assert said.split() == ["Priya", "4711+Priya@users.noreply.github.com"] * 2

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
    sketch = str(ROOT / "tests/arms/sketch")
    shown = refused(start, online, "submit", "wave", "--sim", "--arm", sketch)
    assert "Others don't know the arm" in shown
