"""Agreeing to a robot skill's scenes and check, and final tests in scenes that nobody has seen."""

import re
from pathlib import Path

import pytest
import yaml
from pydantic import TypeAdapter
from typer.testing import CliRunner, Result

from conftest import changed_skill
from ropaca import approval, library, recorder
from ropaca.cli import app, approving, words
from ropaca.schemas.skill import Success

CHECK: TypeAdapter[Success] = TypeAdapter(Success)
ARM = Path(__file__).parent / "arms/sketch"
SCENE = """
from ropaca.sdk import World, scene


@scene
def one_cube(world: World, **options: object) -> None:
    world.place("red cube")
"""


@pytest.fixture(autouse=True)
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ROPACA_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("ROPACA_ARM", str(ARM))
    monkeypatch.setenv("NO_COLOR", "1")


@pytest.fixture
def mine(tmp_path: Path) -> Path:
    """A robot skill that someone is writing."""
    folder = Path(
        changed_skill(tmp_path, "wave", ("scene: scene.py", "scene: table.py"), file="skill.yaml")
    )
    (folder / "table.py").write_text(SCENE)
    return folder


def ropaca(*words: object) -> Result:
    return CliRunner().invoke(app, [str(word) for word in words])


def change(file: Path, old: str, new: str) -> None:
    text = file.read_text()
    assert old in text
    file.write_text(text.replace(old, new, 1))


@pytest.mark.parametrize(
    ("file", "old", "new", "same"),
    [
        ("skill.py", "# Every arm", "# Each arm", True),
        ("skill.yaml", "version: 0", "version: 9", True),
        ("skill.yaml", "min_joints: 3", "min_joints: 4", True),
        ("table.py", "red", "blue", False),
        ("skill.yaml", "check: completed", "check: object_lifted\n  object: red cube", False),
        ("skill.yaml", "timeout_s: ", "timeout_s: 1", False),
        (
            "skill.yaml",
            "requires:",
            "requires:\n  region: {shape: table_arc, radius_mm: [200, 201], height_mm: [0, 1],"
            " approach: any}",
            False,
        ),
    ],
)
def test_what_may_change_after_someone_has_agreed(
    mine: Path, file: str, old: str, new: str, same: bool
) -> None:
    _, skill = library.skill(str(mine))
    approval.approve(mine, skill, {"times": 1})
    (known,) = approval.of(mine)
    assert approval.holds(known, mine, skill)
    change(mine / file, old, new)
    assert approval.holds(known, mine, library.skill(str(mine))[1]) is same


def test_new_files_and_other_options_are_changes_too(mine: Path) -> None:
    _, skill = library.skill(str(mine))
    before = approval.mark(mine, skill, {"times": 1})
    assert approval.mark(mine, skill, {"times": 2}) != before
    (mine / "README.md").write_text("Waves.")
    assert approval.mark(mine, skill, {"times": 1}) == before
    (mine / "helper.py").write_text("")
    assert approval.mark(mine, skill, {"times": 1}) != before
    assert approval.of(mine) == []


@pytest.mark.parametrize(
    ("text", "more", "before"),
    [
        (
            "{check: lines_drawn, drawings: {a: [[[200, 0], [250, 0]]]}, timeout_s: 9}",
            {"within_mm": 2},
            "90aeec8e9062300586c5052729706ea5f92d639da185c55e05fbad45b7050fab",
        ),
        (
            "{check: object_in_area, areas: {red cube: {x_mm: [150, 250], y_mm: [50, 150]}}, "
            "timeout_s: 9}",
            {"some_may_be_missing": True},
            "1eb323283dd48d94f0ecc89afbfaffb8c812d31c17185f6700cbf54fcbcec419",
        ),
    ],
)
def test_what_someone_agreed_to_before_a_check_could_do_more_still_holds(
    tmp_path: Path, text: str, more: dict[str, object], before: str
) -> None:
    check = yaml.safe_load(text)
    _, skill = library.skill("pick-cube")

    def mark(success: dict[str, object]) -> str:
        changed = skill.model_copy(update={"success": CHECK.validate_python(success)})
        return approval.mark(tmp_path, changed, {})

    assert mark(check) == before
    assert mark({**check, **more}) != before


def test_each_set_of_options_needs_a_yes(mine: Path) -> None:
    _, skill = library.skill(str(mine))
    for times in (1, 2, 1):
        approval.approve(mine, skill, {"times": times})
    assert sorted(str(each.params["times"]) for each in approval.of(mine)) == ["1", "2"]
    assert not approving.warn(mine, skill)
    change(mine / "table.py", "red", "blue")
    approval.approve(mine, skill, {"times": 1})
    assert approving.warn(mine, skill)  # because of the other one


@pytest.mark.rendering
def test_a_final_test_needs_someone_who_agreed(
    mine: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(approving, "FINAL", 2)
    final = ("test", mine, "--times", "1", "--final")

    refused = ropaca(*final)
    assert (refused.exit_code, "Nobody has agreed" in refused.output) == (2, True)

    scenes = ("skill", "scene", mine, "--times", "1", "--out", tmp_path / "scenes.png")
    shown = ropaca(*scenes)
    assert shown.exit_code == 0, shown.output
    assert (tmp_path / "scenes.png").read_bytes().startswith(b"\x89PNG")
    assert re.search(r"The red cube 1 is \d+ cm in front of", shown.output)
    assert "A run counts as a success if the skill ran to its end." in shown.output
    assert "can't tell whether it did what you want" in shown.output
    assert "run the same command again with --approve" in shown.output
    assert ropaca(*final).exit_code == 2  # looking isn't agreeing

    assert "You agreed to this" in ropaca(*scenes, "--approve").output
    assert "You have agreed to this before." in ropaca(*scenes).output
    for wrong in (("--seed", "1"), ("--true-positions",), ("--trials", "1"), ("--times", "2")):
        assert ropaca(*final, *wrong).exit_code == 2, wrong
    assert not list(recorder.newest())

    done = ropaca(*final)
    assert done.exit_code == 0, done.output
    runs = list(recorder.newest())
    assert len(runs) == 2
    assert re.search(
        r"in simulation:\n  .* Sketch test arm, times 1, speed 0.7: 2 of 2 [^,]*, likely [^,]*$",
        done.output,
        re.M,
    )

    (mine / "README.md").write_text("It worked in 2 of 2 simulated scenes.")
    (mine / "clip.png").write_bytes(b"")
    assert "were changed" not in approving.all_of_them(
        mine, library.skill(str(mine))[1], list(recorder.newest())
    )
    change(mine / "skill.py", "# Every arm", "# Each arm")
    recorder.leave_out(runs[0].id, words.STOPPED_EARLY)
    again = ropaca(*final)
    assert again.output.count("before its files were changed") == 1
    assert again.output.count("1 left out, stopped before all 2 trials were done") == 1
    assert len({run.seed for run in recorder.newest()}) == 4
    assert "(final test)" in ropaca("logs").output

    assert ropaca(*final).exit_code == 0
    enough = ropaca(*final)
    assert enough.exit_code == 2
    assert "wait for a lucky one" in enough.output
    assert len(re.findall(r"^  \d+ \w+ \d+:\d+  Sketch", enough.output, re.M)) == 3
    assert ropaca(*final, "--arm", "so101").exit_code == 0  # another arm has its own

    change(mine / "table.py", "red", "blue")
    refused = ropaca(*final)
    assert (refused.exit_code, "aren't the ones that you agreed to" in refused.output) == (2, True)
    warned = ropaca("test", mine, "--times", "1", "--trials", "1")
    assert (warned.exit_code, "have changed since you agreed" in warned.output) == (0, True)


ALREADY = """\
check: object_in_area
  areas:
    red cube: {x_mm: [0, 900], y_mm: [-900, 900]}"""


@pytest.mark.rendering
def test_a_scene_in_which_there_is_nothing_to_do(mine: Path) -> None:
    change(mine / "skill.yaml", "check: completed", ALREADY)
    done = ropaca("run", mine, "--headless")
    assert done.exit_code == 1
    assert "Everything is already as it should be in the end." in done.output
    assert next(recorder.newest()).invalid.startswith("It never started.")


@pytest.mark.parametrize(
    ("file", "imports"), [("skill.py", "scene"), ("table.py", "skill"), ("skill.py", "helper")]
)
def test_a_skill_and_its_scene_know_nothing_of_each_other(
    mine: Path, file: str, imports: str
) -> None:
    (mine / "helper.py").write_text("")
    (mine / "scene.py").write_text((mine / "table.py").read_text())
    (mine / file).write_text(f"import {imports}\n" + (mine / file).read_text())
    done = ropaca("run", mine, "--headless", "--times", "1")
    assert (f"import of {imports} halted" in done.output) == (imports != "helper"), done.output
