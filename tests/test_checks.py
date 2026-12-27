"""The checks that say whether a run worked. Each has to say no to nothing, and to almost."""

import itertools
import math
import shutil
from pathlib import Path
from typing import Any

import numpy as np
import pytest
import yaml
from pydantic import TypeAdapter

from ropaca import checks, library
from ropaca.checks import Known
from ropaca.objects import UnknownThing, parse
from ropaca.protocol import Pose
from ropaca.runtime.run import Options, simulate
from ropaca.schemas import FileError, load_skill
from ropaca.schemas.skill import Success

LIFTED = 'object_lifted\n  object: "{object}"'
SIDE = "[[[200, 0], [250, 0]]]"

TASKS = Path(__file__).parents[1] / "experiments/skill-maker"
CHECK: TypeAdapter[Success] = TypeAdapter(Success)
LOW = 0.0125

IN_THE_SQUARE = """
check: object_in_area
areas:
  red cube: {x_mm: [150, 250], y_mm: [50, 150]}
timeout_s: 90
"""
ON_ITS_SIDE = """
check: object_in_area
areas:
  red cube: {x_mm: [0, 600], y_mm: [0, 600]}
  blue cube: {x_mm: [0, 600], y_mm: [-600, 0]}
timeout_s: 90
"""
WHATEVER_IS_THERE = ON_ITS_SIDE + "some_may_be_missing: true"
STACK = "{check: objects_stacked, order: [blue cube, red cube], timeout_s: 90}"
TOWER = "{check: objects_stacked, order: [red cube, red cube, red cube], timeout_s: 90}"
ROW = "{check: objects_in_row, objects: [red cube, green cube, blue cube], timeout_s: 90}"
PRESS = "{check: buttons_pressed, order: [red button, blue button, red button], timeout_s: 90}"
CORNER = "{check: lines_drawn, drawings: {corner: [[[200, 0], [250, 0], [250, 40]]]}, timeout_s: 9}"
TOUCH = "{check: objects_touched, order: [red cube, green cube, blue cube], timeout_s: 90}"
LIFT = "{check: object_lifted, object: red cube, timeout_s: 30}"


def check(text: str) -> Success:
    return CHECK.validate_python(yaml.safe_load(text))


def cube(
    words: str, x: float, y: float, z: float = LOW, turn: float = 0, touched: bool = False
) -> Known:
    now = Pose(position=(x, y, z), rotation=(math.cos(turn / 2), 0, 0, math.sin(turn / 2)))
    return Known(parse(f"{words} cube"), (0.025,) * 3, (0.2, 0, LOW), now, touched)


def tipped(known: Known) -> Known:
    """Standing on one of its edges."""
    x, y, _ = known.now.position
    turn = math.radians(45) / 2
    pose = Pose(position=(x, y, 0.0177), rotation=(math.cos(turn), math.sin(turn), 0, 0))
    return known._replace(now=pose)


RED, BLUE = cube("red", 0.2, 0.1), cube("blue", 0.2, -0.1)
UP = 0.0375  # on another cube
THREE = [cube("red", 0.2, 0), cube("green", 0.2, 0.05), cube("blue", 0.2, -0.06)]


@pytest.mark.parametrize(
    ("text", "known", "right"),
    [
        (LIFT, [cube("red", 0.2, 0, 0.07, touched=True)], True),
        (LIFT, [cube("red", 0.2, 0)], False),
        (LIFT, [cube("red", 0.2, 0, 0.04, touched=True)], False),  # not far enough
        (LIFT, [cube("red", 0.2, 0, 0.07)], False),  # it flies, or lies on something
        (LIFT, [cube("blue", 0.2, 0, 0.07, touched=True), RED], False),
        (IN_THE_SQUARE, [RED], True),
        (IN_THE_SQUARE, [cube("red", 0.23, 0.07)], True),
        (IN_THE_SQUARE, [cube("red", 0.24, 0.1)], False),  # over the edge
        (IN_THE_SQUARE, [cube("red", 0.235, 0.1, turn=0.8)], False),  # one corner is
        (IN_THE_SQUARE, [cube("red", 0.2, 0.1, 0.05)], False),  # above it
        (IN_THE_SQUARE, [RED._replace(touched=True)], False),
        (IN_THE_SQUARE, [RED, cube("red", 0.2, -0.1)], False),  # only one of two
        (IN_THE_SQUARE, [BLUE], False),
        (IN_THE_SQUARE, [], False),
        (ON_ITS_SIDE, [RED, cube("red", 0.2, 0.02), BLUE, cube("blue", 0.2, -0.02)], True),
        (ON_ITS_SIDE, [RED, cube("red", 0.2, 0.01), BLUE], False),  # on the line
        (ON_ITS_SIDE, [RED, BLUE, cube("blue", 0.25, 0.1)], False),
        (ON_ITS_SIDE, [RED, cube("blue", 0.2, -0.1, UP), BLUE], False),
        (ON_ITS_SIDE, [BLUE], False),
        (WHATEVER_IS_THERE, [RED, BLUE], True),
        (WHATEVER_IS_THERE, [BLUE], True),
        (WHATEVER_IS_THERE, [cube("blue", 0.2, 0.1)], False),
        (WHATEVER_IS_THERE, [cube("red", 0.2, 0.1, -0.5), BLUE], False),  # it fell off the table
        (WHATEVER_IS_THERE, [cube("green", 0.2, 0.1)], False),
        (WHATEVER_IS_THERE, [], False),
        (STACK, [cube("red", 0.2, 0.1, UP), cube("blue", 0.205, 0.1)], True),
        (STACK, [cube("blue", 0.2, 0.1, UP), cube("red", 0.205, 0.1)], False),
        (STACK, [cube("red", 0.2, 0.1, UP), cube("blue", 0.215, 0.1)], False),
        (STACK, [cube("red", 0.2, 0.1, UP + 0.005), cube("blue", 0.2, 0.1)], False),
        (STACK, [cube("red", 0.2, 0.1, UP, touched=True), cube("blue", 0.2, 0.1)], False),
        (STACK, [RED, cube("blue", 0.205, 0.1)], False),  # inside each other
        (STACK, [cube("red", 0.2, 0.1, UP)], False),
        (TOWER, [cube("red", 0.2, 0, z) for z in (LOW + 0.05, LOW, LOW + 0.025)], True),
        (TOWER, [cube("red", 0.2, 0, z) for z in (LOW, LOW + 0.025)], False),
        (TOWER, [cube("red", 0.2, 0), cube("red", 0.2, 0, UP), cube("red", 0.2, 0.05)], False),
        (ROW, THREE, True),
        (ROW, [*THREE[:2], cube("blue", 0.209, -0.06)], True),
        (ROW, [cube("red", 0.215, 0), *THREE[1:]], False),
        (ROW, [*THREE[:2], cube("blue", 0.2, -0.13)], False),
        (ROW, [RED, cube("green", 0.2, 0.1, UP), cube("blue", 0.2, 0.1, UP + 0.025)], False),
        (ROW, THREE[:2], False),
        (ROW, [*THREE, cube("red", 0.2, 0.1)], False),
        (ROW, [THREE[0]._replace(touched=True), *THREE[1:]], False),
    ],
)
def test_where_things_have_to_be(text: str, known: list[Known], right: bool) -> None:
    result = checks.judge(check(text), {}, known, [])
    assert result.success is right
    assert right or result.message


def test_a_thing_on_its_edge_takes_up_more_room() -> None:
    text = IN_THE_SQUARE.replace("[150, 250]", "[187, 213]").replace("[50, 150]", "[87, 113]")
    assert checks.judge(check(text), {}, [RED], []).success
    assert not checks.judge(check(text), {}, [tipped(RED)], []).success


def test_a_ball_is_as_wide_as_it_is_tall() -> None:
    text = IN_THE_SQUARE.replace("cube", "ball")
    ball = RED._replace(thing=parse("red ball"))
    turned = ball._replace(now=Pose(position=(0.2375, 0.1, LOW), rotation=(0.9, 0.3, 0.3, 0.1)))
    assert checks.judge(check(text), {}, [turned], []).success
    aside = ball._replace(now=Pose(position=(0.2385, 0.1, LOW)))
    assert not checks.judge(check(text), {}, [aside], []).success


@pytest.mark.parametrize(
    ("colours", "message"),
    [
        (["red", "green", "blue"], ""),
        ([], "The arm touched nothing."),
        (["green", "red"], "The arm touched the green cube, then the red cube."),
        (["red", "green"], "The arm touched the red cube, then the green cube."),
        (
            ["red", "green", "blue", "yellow"],
            "The arm touched the red cube, then the green cube, then the blue cube, then the "
            "yellow cube.",
        ),
    ],
)
def test_the_order_of_touching(colours: list[str], message: str) -> None:
    touched = [parse(f"{colour} cube") for colour in colours]
    result = checks.judge(check(TOUCH), {}, [], touched)
    assert (result.success, result.message) == (not message, message)


@pytest.mark.parametrize(
    ("colours", "message"),
    [
        (["red", "blue", "red"], ""),
        ([], "The arm pressed nothing."),
        (["red", "blue"], "The arm pressed the red button, then the blue button."),
        (
            ["red", "red", "blue"],
            "The arm pressed the red button, then the red button, then the blue button.",
        ),
    ],
)
def test_the_order_of_pressing(colours: list[str], message: str) -> None:
    pressed = [parse(f"{colour} button") for colour in colours]
    result = checks.judge(check(PRESS), {}, [], pressed=pressed)
    assert (result.success, result.message) == (not message, message)


def dots(*corners: tuple[float, float], off: float = 0) -> list[tuple[float, float]]:
    """A line of dots through these corners, in metres, and how far it is beside them."""
    parts = [np.linspace(*pair, 40) for pair in itertools.pairwise(corners)]
    return [(x, y + off) for x, y in np.concatenate(parts).tolist()]


A, B, C = (0.2, 0.0), (0.25, 0.0), (0.25, 0.04)


@pytest.mark.parametrize(
    ("drawn", "message"),
    [
        (dots(A, B, C), ""),
        (dots(C, B, A, off=0.004), ""),
        (dots(B, C) + dots(A, B), ""),
        ([], "Nothing was drawn."),
        (dots(A, B, C, off=0.007), "There is a line 7 mm away from where the corner should be."),
        (dots(A, B), "A part of the corner is missing."),
        (dots(A, B)[:-12] + dots(B, C)[12:], "A part of the corner is missing."),
        (dots(A, C), "There is a line 22 mm away from where the corner should be."),
        (
            dots(A, B, C, (0.2, 0.04)),
            "There is a line 40 mm away from where the corner should be.",
        ),
    ],
)
def test_what_has_to_be_drawn(drawn: list[tuple[float, float]], message: str) -> None:
    result = checks.judge(check(CORNER), {}, [], drawn=drawn)
    assert (result.success, result.message) == (not message, message)


def test_a_drawing_can_have_to_be_more_exact() -> None:
    strict = check(CORNER.replace("timeout_s", "within_mm: 2, timeout_s"))
    assert checks.judge(strict, {}, [], drawn=dots(A, B, C, off=0.0015)).success
    off = checks.judge(strict, {}, [], drawn=dots(A, B, C, off=0.0024))
    assert off.message == "There is a line 2.4 mm away from where the corner should be."
    short = checks.judge(strict, {}, [], drawn=dots(A, B, (0.25, 0.037)))
    assert short.message == "A part of the corner is missing."
    assert "at most 2 mm away" in checks.meaning(strict, {})


def test_the_user_names_the_drawing() -> None:
    success = check(
        "{check: lines_drawn, drawings: {long: [[[200, 0], [250, 0]]], short: [[[200, 0], "
        "[220, 0]]]}, drawing: '{shape}', timeout_s: 9}"
    )
    drawn = dots(A, B)
    assert checks.judge(success, {"shape": "long"}, [], drawn=drawn).success
    assert not checks.judge(success, {"shape": "short"}, [], drawn=drawn).success


def test_the_user_names_the_thing() -> None:
    success = check("{check: object_lifted, object: '{what}', timeout_s: 30}")
    held = [cube("blue", 0.2, 0, 0.07, touched=True)]
    assert checks.judge(success, {"what": "blue cube"}, held, []).success
    assert not checks.judge(success, {"what": "red cube"}, held, []).success
    with pytest.raises(UnknownThing):
        checks.judge(success, {"what": "sock"}, held, [])


@pytest.mark.parametrize(
    ("text", "meaning"),
    [
        (LIFT, "the arm holds the red cube up"),
        (
            IN_THE_SQUARE,
            "every red cube lies completely in the area 15 to 25 cm in front of the middle of the "
            "arm's base, and 5 to 15 cm to its left",
        ),
        (
            IN_THE_SQUARE.replace("[50, 150]", "[-150, -52]"),
            "every red cube lies completely in the area 15 to 25 cm in front of the middle of the "
            "arm's base, and 5.2 to 15 cm to its right",
        ),
        (
            IN_THE_SQUARE.replace("[50, 150]", "[-50, 100]"),
            "every red cube lies completely in the area 15 to 25 cm in front of the middle of the "
            "arm's base, and from 5 cm to its right to 10 cm to its left",
        ),
        (
            IN_THE_SQUARE + "some_may_be_missing: true",
            "every red cube lies completely in the area 15 to 25 cm in front of the middle of the "
            "arm's base, and 5 to 15 cm to its left. Some of these may be missing from the start, "
            "but not all",
        ),
        (STACK, "there is a stack of the blue cube, and then the red cube, from the bottom up"),
        (
            ROW,
            "the red cube, and the green cube, and the blue cube lie in a straight line, no more "
            "than 12 cm from one to the next",
        ),
        (
            TOUCH,
            "the arm touched the red cube, then the green cube, then the blue cube, and nothing "
            "else",
        ),
        (
            PRESS,
            "the arm pressed the red button, then the blue button, then the red button, and "
            "nothing else",
        ),
        (
            CORNER,
            "the corner is drawn on the table as one line, at most 5 mm away from where it should "
            "be, and nothing else is",
        ),
        ("{check: completed, timeout_s: 30}", "the skill ran to its end"),
    ],
)
def test_someone_who_watches_knows_what_to_look_for(text: str, meaning: str) -> None:
    assert checks.meaning(check(text), {}) == meaning


@pytest.mark.parametrize(
    ("old", "new", "why"),
    [
        (LIFTED, "object_lifted", "`object` is missing"),
        (LIFTED, "object_lifted\n  object: red sock", 'can\'t look for "red sock"'),
        (LIFTED, 'object_lifted\n  object: "{thing}"', "no such option"),
        (LIFTED, 'object_lifted\n  object: "{speed}"', "no such option with words"),
        (LIFTED, "object_in_area", "areas"),
        (LIFTED, "object_in_area\n  areas: {}", "at least 1"),
        (LIFTED, "objects_touched\n  order: [red cube, red cube]", "Name each thing once"),
        (LIFTED, "buttons_pressed\n  order: [red cube]", "Nobody can press a red cube"),
        (LIFTED, "lines_drawn\n  drawings: {dot: [[[200, 0]]]}", "at least 2"),
        (LIFTED, f"lines_drawn\n  drawings: {{a: {SIDE}, b: {SIDE}}}", "which one is right"),
        (LIFTED, f"lines_drawn\n  drawings: {{a: {SIDE}}}\n  drawing: b", "no drawing called"),
        (LIFTED, f'lines_drawn\n  drawings: {{a: {SIDE}}}\n  drawing: "{{object}}"', "choices"),
        (
            LIFTED,
            f"lines_drawn\n  drawings: {{a: {SIDE}}}\n  within_mm: 6",
            "equal to 5, but it is 6",
        ),
        (LIFTED, "object_thrown", "object_thrown"),
    ],
)
def test_a_manifest_with_a_mistake_in_its_check(
    tmp_path: Path, old: str, new: str, why: str
) -> None:
    text = (library.skill("pick-cube")[0] / "skill.yaml").read_text()
    assert text.count(old) == 1
    (tmp_path / "skill.yaml").write_text(text.replace(old, new))
    with pytest.raises(FileError) as caught:
        load_skill(tmp_path / "skill.yaml")
    assert why in str(caught.value)


NOTHING = """
from ropaca.sdk import Context, Result, skill


@skill
def nothing(ctx: Context) -> Result:
    return ctx.check_success()
"""


@pytest.mark.rendering
@pytest.mark.parametrize(
    ("task", "text"),
    [
        ("push-into-square", IN_THE_SQUARE),
        ("stack-red-on-blue", STACK),
        ("sort-by-colour", ON_ITS_SIDE),
        ("line-up", ROW),
        ("touch-in-order", TOUCH),
    ],
)
def test_in_a_whole_run(tmp_path: Path, task: str, text: str) -> None:
    """With the robot skills of the go/no-go test, and with one that does nothing."""

    def result(folder: Path) -> Any:
        skill = load_skill(folder / "skill.yaml")
        run = simulate("so101", library.arm("so101"), folder, skill, {}, Options(seed=1))
        assert not run.invalid
        assert run.result
        return run.result

    folder = shutil.copytree(TASKS / task, tmp_path / task)
    manifest = yaml.safe_load((folder / "skill.yaml").read_text())
    manifest["success"] = yaml.safe_load(text)
    (folder / "skill.yaml").write_text(yaml.safe_dump(manifest))
    done = result(folder)
    assert done.success, done.message
    (folder / "skill.py").write_text(NOTHING)
    assert not result(folder).success
