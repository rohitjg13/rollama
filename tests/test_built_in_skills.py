"""The built-in skills do what they say in simulation, and their checks refuse what isn't right.

Without the camera, which is faster. scripts/measure.py finds out how often they work with it."""

import random
import runpy
from pathlib import Path

import numpy as np
import pytest

from conftest import changed_skill
from ropaca import checks, library, recorder
from ropaca.recorder import Run
from ropaca.runtime.run import Options, Params, simulate
from ropaca.schemas.skill import LinesDrawn
from ropaca.types import TICK

pytestmark = pytest.mark.usefixtures("home")

# With options to try them with.
SKILLS: dict[str, Params] = {
    "stack-cubes": {"top": "green cube"},
    "sort-by-colour": {"right": "yellow cube"},
    "draw-shape": {"shape": "star", "speed": 1.0},
    "press-button": {"button": "green button"},
    "tic-tac-toe": {"speed": 1.0},
}
NOTHING = """
from ropaca.sdk import skill

@skill
def nothing(ctx, **options):
    return ctx.check_success()
"""
# What to change in skill.py so that it nearly works, and what the check says then.
NEARLY = [
    ("stack-cubes", ("put_down(lower,", "put_down((0.2, 0),"), "There is no stack"),
    ("sort-by-colour", ("range(14)", "range(1)"), "completely in its area"),
    ("draw-shape", ("MIDDLE = 230", "MIDDLE = 234"), "mm away from where the star should be"),
    ("draw-shape", ("in SHAPES[shape]]", "in SHAPES[shape][:-1]]"), "part of the star is missing"),
    ("press-button", ("    ctx.arm.home()", "    ctx.arm.press(found[0])"), "then the green"),
    ("tic-tac-toe", ("+ last[1]) / 2)", "+ last[1]) / 2 + 0.02)"), "aren't in a straight line"),
]


def run(path: str, params: Params) -> Run:
    folder, skill = library.skill(path)
    defaults = {name: param.default for name, param in skill.params.items() if param.default}
    options = Options(seed=1, true_positions=True)
    return simulate("so101", library.arm("so101"), folder, skill, {**defaults, **params}, options)


def judged(path: str, name: str) -> tuple[bool | None, str]:
    result = run(path, SKILLS[name]).result
    assert result
    return result.success, result.message


@pytest.mark.parametrize("name", SKILLS)
def test_it_works(name: str) -> None:
    assert judged(name, name) == (True, "")


@pytest.mark.parametrize("name", SKILLS)
def test_doing_nothing_is_no_success(name: str, tmp_path: Path) -> None:
    path = changed_skill(tmp_path, name, file="skill.yaml")
    (tmp_path / name / "skill.py").write_text(NOTHING)
    assert judged(path, name)[0] is False


@pytest.mark.parametrize(("name", "change", "why"), NEARLY)
def test_nearly_is_no_success(name: str, change: tuple[str, str], why: str, tmp_path: Path) -> None:
    success, message = judged(changed_skill(tmp_path, name, change, file="skill.py"), name)
    assert success is False
    assert why in message


def test_the_check_has_the_same_shapes_as_the_skill() -> None:
    folder, skill = library.skill("draw-shape")
    shapes = runpy.run_path(str(folder / "skill.py"))["SHAPES"]
    assert isinstance(skill.success, LinesDrawn)
    assert skill.params["shape"].choices == list(shapes) == list(skill.success.drawings)
    for name, points in shapes.items():
        _, (line,) = checks.lines(skill.success, {"shape": name})
        assert np.abs(line * 1000 - points).max() <= 0.501


def test_dancing_keeps_to_the_beat() -> None:
    ended = run("dance", {"bpm": 90, "bars": 3})
    assert ended.result
    assert ended.result.success
    moves = np.abs(np.diff(recorder.targets(ended), axis=0)).max(axis=1) > 1e-6
    begins = np.flatnonzero(moves[1:] & ~moves[:-1]) * TICK
    beats = (begins[1:-1] - begins[1]) / (60 / 90)  # without the way there, and the way home
    assert len(beats) >= 9
    assert np.abs(beats - beats.round()).max() < 0.1


def test_a_crooked_row_gets_straight(tmp_path: Path) -> None:
    """The arm puts each cube that goes to the middle of the board 15 mm beside it, and the robot
    skill only cares in the end."""
    crooked = (
        ("ctx.arm.put_down(to,", "ctx.arm.put_down((to[0], to[1] + 0.015 * (to == BOARD[4])),"),
        ("EXACT, NEAR = 0.009,", "EXACT, NEAR = 0.016,"),
    )
    path = changed_skill(tmp_path, "tic-tac-toe", *crooked, file="skill.py")
    assert judged(path, "tic-tac-toe") == (True, "")
    never = changed_skill(
        tmp_path, "tic-tac-toe", ("speed, IN_LINE)", "speed, 1)"), file="skill.py"
    )
    assert judged(never, "tic-tac-toe")[1] == "They aren't in a straight line."


def test_the_player_never_loses_a_game() -> None:
    game = runpy.run_path(str(library.skill("tic-tac-toe")[0] / "skill.py"))
    for seed in range(20):
        chance = random.Random(seed)  # noqa: S311 - it is only a game
        sides = [{(0.2, side * y) for y in (0.12, 0.14, 0.16)} for side in (1, -1)]
        for turn in range(40):
            mine, theirs = sides[turn % 2], sides[1 - turn % 2]
            moves = game["moves"](mine, theirs)
            start, to = chance.choice(moves) if turn % 2 else game["best"](mine, theirs)[0]
            assert (start, to) in moves
            sides[turn % 2] = mine - {start} | {to}
            if game["won"](sides[turn % 2]):
                break
        assert game["won"](sides[0])
