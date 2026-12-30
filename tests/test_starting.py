"""`ropaca skill new`: the folder of a new skill, which already runs."""

import ast
from pathlib import Path

import pytest
from typer.testing import CliRunner

from ropaca import library
from ropaca.cli import app, starting
from ropaca.runtime.run import Options, simulate


@pytest.fixture(autouse=True)
def here(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.chdir(tmp_path)
    return tmp_path


def test_the_first_minute_ends_with_an_arm_that_moves() -> None:
    done = CliRunner().invoke(app, ["skill", "new", "draw-a-star"])
    assert done.exit_code == 0, done.output
    assert "ropaca run ./draw-a-star --sim\n" in done.output
    folder, skill = library.skill("./draw-a-star")
    assert skill.name == "draw-a-star"
    assert "def draw_a_star(ctx" in (folder / "skill.py").read_text()
    for arm in library._names("profiles", "profile.yaml"):
        run = simulate(arm, library.arm(arm), folder, skill, {}, Options(seed=1))
        assert run.result
        assert run.result.success, (arm, run.result.message)


def test_a_copy_of_another_skill(here: Path) -> None:
    done = CliRunner().invoke(app, ["skill", "new", "grab", "--from", "pick-cube"])
    assert done.exit_code == 0, done.output
    assert 'ropaca run ./grab --sim --object "red cube"\n' in done.output
    origin, old = library.skill("pick-cube")
    folder, skill = library.skill("./grab")
    assert (skill.name, skill.version) == ("grab", "0.1.0")
    assert skill.success == old.success
    # The notes in the manifest are still there, and so is the scene.
    assert "# where the hand must be able to work" in (folder / "skill.yaml").read_text()
    assert (folder / "scene.py").read_text() == (origin / "scene.py").read_text()
    # What was measured for the other one isn't true for this one.
    text = (folder / "README.md").read_text()
    assert "began as a copy of `pick-cube`" in text
    assert "**Tested:** not yet" in text
    assert "of 100 trials" not in text
    assert (folder / "LICENSE").exists()
    assert not any(b"\r" in file.read_bytes() for file in folder.iterdir())  # on any system


@pytest.mark.parametrize("name", ["true", "123", "class", "3-dots"])
def test_names_that_mean_something_else_elsewhere(name: str) -> None:
    folder, skill = starting.new(name, str(starting.STARTER))
    assert skill.name == name
    ast.parse((folder / "skill.py").read_text())


@pytest.mark.parametrize(
    ("name", "source", "why"),
    [
        ("Draw a star", "wave", "can't be the name"),
        ("../star", "wave", "can't be the name"),
        ("wave", "wave", "already is a skill"),
        ("taken", "wave", "already is a folder"),
        ("star", "wvae", "Did you mean `wave`?"),
        ("star", "pick-red-cube", "it has no code to start from"),
    ],
)
def test_what_it_refuses(here: Path, name: str, source: str, why: str) -> None:
    (here / "taken").mkdir()
    done = CliRunner().invoke(app, ["skill", "new", name, "--from", source])
    assert done.exit_code == 2
    assert why in " ".join(done.output.split())
    assert sorted(path.name for path in here.iterdir()) == ["taken"]


def test_a_link_does_not_bring_a_file_along(here: Path) -> None:
    secret = here / "secret"
    secret.write_text("mine")
    folder, _ = starting.new("one", "wave")
    (folder / "notes").symlink_to(secret)
    copy, _ = starting.new("two", "./one")
    assert (copy / "notes").is_symlink()
