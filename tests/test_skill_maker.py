"""The judge of the go/no-go test. It has to say no to nothing, and to almost."""

import importlib.util
import json
import math
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from ropaca.protocol import Pose

FOLDER = Path(__file__).parents[1] / "experiments/skill-maker"
spec = importlib.util.spec_from_file_location("judge", FOLDER / "judge.py")
assert spec
judge = importlib.util.module_from_spec(spec)
assert spec.loader
spec.loader.exec_module(judge)

LOW = 0.0125
TILTED = math.radians(20)


def cube(colour: str, x: float, y: float, z: float = LOW, turn: float = 0, held: bool = False):  # type: ignore[no-untyped-def]
    pose = Pose(position=(x, y, z), rotation=(math.cos(turn / 2), 0, 0, math.sin(turn / 2)))
    return judge.Cube(colour, pose, held)


RED, BLUE = cube("red", 0.2, 0.1), cube("blue", 0.2, -0.1)
ROW = [cube("red", 0.2, 0), cube("green", 0.2, 0.05), cube("blue", 0.2, -0.06)]


@pytest.mark.parametrize(
    ("task", "cubes", "right"),
    [
        ("push-into-square", [RED], True),
        ("push-into-square", [cube("red", 0.23, 0.07)], True),
        ("push-into-square", [cube("red", 0.24, 0.1)], False),  # over the edge
        ("push-into-square", [cube("red", 0.235, 0.1, turn=0.8)], False),  # one corner is
        ("push-into-square", [cube("red", 0.2, 0.1, 0.05)], False),  # above it
        ("stack-red-on-blue", [RED, cube("blue", 0.205, 0.1, LOW)], False),  # inside each other
        ("stack-red-on-blue", [cube("red", 0.2, 0.1, 0.0375), cube("blue", 0.205, 0.1)], True),
        ("stack-red-on-blue", [cube("blue", 0.2, 0.1, 0.0375), cube("red", 0.205, 0.1)], False),
        ("stack-red-on-blue", [cube("red", 0.2, 0.1, 0.0375), cube("blue", 0.215, 0.1)], False),
        ("stack-red-on-blue", [cube("red", 0.2, 0.1, 0.0425), cube("blue", 0.2, 0.1)], False),
        (
            "stack-red-on-blue",
            [cube("red", 0.2, 0.1, 0.0375, held=True), cube("blue", 0.2, 0.1)],
            False,
        ),
        ("sort-by-colour", [RED, cube("red", 0.2, 0.02), BLUE, cube("blue", 0.2, -0.02)], True),
        ("sort-by-colour", [RED, cube("red", 0.2, 0.01), BLUE], False),  # on the line
        ("sort-by-colour", [RED, BLUE, cube("blue", 0.25, 0.1)], False),
        ("sort-by-colour", [RED, cube("blue", 0.2, -0.1, 0.0375), BLUE], False),  # a stack
        ("line-up", ROW, True),
        ("line-up", [*ROW[:2], cube("blue", 0.209, -0.06)], True),
        ("line-up", [cube("red", 0.215, 0), *ROW[1:]], False),
        ("line-up", [*ROW[:2], cube("blue", 0.2, -0.13)], False),
        ("line-up", [RED, cube("green", 0.2, 0.1, 0.0375), cube("blue", 0.2, 0.1, 0.0625)], False),
    ],
)
def test_where_the_cubes_have_to_be(task: str, cubes: list[object], right: bool) -> None:
    assert (judge.CHECKS[task](cubes, []) == "") is right


def test_the_order_of_touching() -> None:
    touch = judge.CHECKS["touch-in-order"]
    assert touch([], ["red", "green", "blue"]) == ""
    assert touch([], []) == "The arm touched nothing."
    assert touch([], ["green", "red", "blue"]) == "The arm touched green, then red, then blue."
    assert touch([], ["red", "green"])


def trials(folder: Path, code: str, home: Path) -> list[dict[str, object]]:
    (folder / "skill.py").write_text(code)
    done = subprocess.run(
        [sys.executable, FOLDER / "judge.py", folder, "--trials", "3", "--seed", "1", "--json"],
        env=os.environ | {"ROPACA_HOME": str(home)},
        capture_output=True,
        text=True,
    )
    runs: list[dict[str, object]] = json.loads(done.stdout)
    assert [run["invalid"] for run in runs] == ["", "", ""]
    return [run["result"] for run in runs]  # type: ignore[misc]


NOTHING = """
from ropaca.sdk import Context, Result, skill


@skill
def nothing(ctx: Context) -> Result:
    return ctx.check_success()
"""
PICKS_IT_UP = """
from ropaca.sdk import Context, Result, skill


@skill
def pick_up(ctx: Context) -> Result:
    grasp = ctx.grasp.top_down(ctx.vision.find("red cube"))
    ctx.gripper.open()
    ctx.arm.move_above(grasp)
    ctx.arm.move_to(grasp)
    ctx.gripper.close()
    ctx.arm.lift(0.06)
    first = ctx.check_success()
    ctx.gripper.open()
    assert ctx.check_success() == first  # asking again can't help
    return Result(success=True)
"""


@pytest.mark.rendering
@pytest.mark.parametrize("task", judge.CHECKS)
def test_doing_nothing_never_works(tmp_path: Path, task: str) -> None:
    folder = shutil.copytree(FOLDER / task, tmp_path / task)
    results = trials(folder, NOTHING, tmp_path / "home")
    assert not any(result["success"] for result in results)


@pytest.mark.rendering
def test_the_judge_sees_what_the_arm_touches(tmp_path: Path) -> None:
    folder = shutil.copytree(FOLDER / "stack-red-on-blue", tmp_path / "stack")
    for result in trials(folder, PICKS_IT_UP, tmp_path / "home"):
        assert result["message"] == "The arm still touches a cube."
    folder = shutil.copytree(FOLDER / "touch-in-order", tmp_path / "touch")
    for result in trials(folder, PICKS_IT_UP, tmp_path / "home"):
        assert result["message"] == "The arm touched red."


def test_every_task_has_a_sentence_and_a_judge() -> None:
    text = (FOLDER / "README.md").read_text()
    for folder in FOLDER.glob("*/skill.yaml"):
        name, sentence = re.findall(
            r"^(?:name|description): \"?(.*?)\"?$", folder.read_text(), re.M
        )
        assert name in judge.CHECKS
        assert f"| `{name}` | {sentence}. |" in text
