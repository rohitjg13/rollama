import sys
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from conftest import SHORTER, changed_skill
from ropaca import frames, library
from ropaca.matcher import Check, Level, Trials, compare, level
from ropaca.protocol import Pose, Refused
from ropaca.robot import Robot
from ropaca.runtime.planner import Planner
from ropaca.runtime.run import planner_for
from ropaca.schemas.skill import Compute
from test_schemas import LEARNED

FITS = [Check("joints", True, "5 (needs 5)")]
MISSING = [*FITS, Check("camera", False, "needs a front camera")]


@pytest.mark.parametrize(
    ("checks", "worked", "total", "expected"),
    [
        (FITS, 0, 0, Level.UNTESTED),
        (FITS, 19, 19, Level.UNTESTED),  # one short of enough
        (FITS, 14, 20, Level.VERIFIED),
        (FITS, 13, 20, Level.UNRELIABLE),
        (MISSING, 20, 20, Level.NOT_COMPATIBLE),  # no result makes up for a missing camera
    ],
)
def test_levels(checks: list[Check], worked: int, total: int, expected: Level) -> None:
    assert level(checks, Trials(worked, total)) is expected


@pytest.mark.parametrize(
    ("worked", "total", "text"),
    [
        (18, 20, "18 of 20 (90%, likely 70-97%)"),  # the example in the specification
        (0, 20, "0 of 20 (0%, likely 0-16%)"),
        (20, 20, "20 of 20 (100%, likely 84-100%)"),
        (199, 200, "199 of 200 (99%, likely 97-100%)"),
        (1, 300, "1 of 300 (1%, likely 0-2%)"),
        (90, 100, "90 of 100 (90%, likely 83-94%)"),
        (0, 0, "no trials"),
    ],
)
def test_a_percentage_always_comes_with_its_count(worked: int, total: int, text: str) -> None:
    assert str(Trials(worked, total)) == text


def look(robot: Robot, folder: Path, *changes: tuple[str, str]) -> list[Check]:
    """How a robot suits pick-cube, with some of its needs changed."""
    _, wants = library.skill(changed_skill(folder, "pick-cube", *changes, file="skill.yaml"))
    return compare(wants, planner_for(robot, wants))


def test_an_arm_that_has_everything(sketch: Robot, tmp_path: Path) -> None:
    checks = look(sketch, tmp_path, SHORTER)
    assert [check.name for check in checks if not check.ok] == []
    assert {check.name for check in checks} == {"joints", "gripper", "payload", "reach", "camera"}


def test_fingers_that_can_only_close_across_are_enough(
    sketch: Robot, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Close to the arm, a wide hand can hit the base with one finger, but not when it is turned."""
    way_down = Planner.way_down

    def only_across(self: Planner, pose: Pose, *others: Any, **more: Any) -> Any:
        assert pose.rotation
        x, y, _ = np.abs(frames.matrix(pose.rotation).T @ pose.position)
        if y > x:
            raise Refused("out_of_reach", "One finger would hit the base.")
        return way_down(self, pose, *others, **more)

    monkeypatch.setattr(Planner, "way_down", only_across)
    assert all(check.ok for check in look(sketch, tmp_path, SHORTER))


@pytest.mark.parametrize(
    ("old", "new", "name", "text"),
    [
        ("min_joints: 5", "min_joints: 6", "joints", "5 (needs 6)"),
        ("min_opening_mm: 35", "min_opening_mm: 150", "gripper", "(needs 150 mm)"),
        ("type: two_finger", "type: pivot", "gripper", "is a parallel gripper"),
        ("payload_g: 30", "payload_g: 5000", "payload", "(needs 5000 g)"),
        ("radius_mm: [170, 250]", "radius_mm: [170, 900]", "reach", "beyond 28 cm (needs 90 cm)"),
        ("radius_mm: [170, 250]", "radius_mm: [10, 250]", "reach", "(needs 1 cm)"),
        ("angle_deg: [-45, 45]", "angle_deg: [-179, 179]", "reach", "degrees to the side"),
        ("role: front", "role: wrist", "camera", "needs a wrist camera"),
        ("min_width: 640", "min_width: 4000", "camera", "(needs 4000x480)"),
        ('sdk: ">=0.1,<0.2"', 'sdk: ">=7"', "sdk", "(needs >=7)"),
    ],
)
def test_what_is_missing_comes_first_and_says_what_is_needed(
    sketch: Robot, tmp_path: Path, old: str, new: str, name: str, text: str
) -> None:
    missing, *others = look(sketch, tmp_path, SHORTER, (old, new))
    assert (missing.name, missing.ok) == (name, False)
    assert text in missing.text
    assert all(check.ok for check in others)


def test_a_computer_that_is_too_small_is_refused(sketch: Robot) -> None:
    _, wants = library.skill("wave")
    more = wants.model_copy(
        update={
            "requires": wants.requires.model_copy(
                update={"compute": Compute(ram_gb=4000, gpu="required")}
            )
        }
    )
    checks = compare(more, planner_for(sketch, more))
    unknown = {"memory"} if sys.platform == "win32" else set()  # Python can't tell it there
    assert {check.name for check in checks if not check.ok} == {"memory", "gpu"} - unknown


def test_a_learned_skill_is_refused_on_an_arm_it_never_saw(sketch: Robot, tmp_path: Path) -> None:
    (tmp_path / "skill.yaml").write_text(LEARNED)
    (tmp_path / "scene.py").touch()
    _, wants = library.skill(str(tmp_path))
    missing = [check for check in compare(wants, planner_for(sketch, wants)) if not check.ok]
    assert "learned on so101 only" in {check.name: check.text for check in missing}["model"]
