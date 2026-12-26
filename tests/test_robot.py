"""The arm's geometry, in rollama's frames, and what happens when a profile doesn't match it."""

import shutil
from pathlib import Path

import mujoco
import numpy as np
import pytest

from conftest import SKETCH
from rollama.robot import TOOL, Robot
from rollama.schemas import FileError
from rollama.types import Array


def tool(robot: Robot, joints: Array) -> tuple[Array, Array]:
    data = mujoco.MjData(robot.model)
    data.qpos[:] = robot.qpos(joints, 0)
    mujoco.mj_forward(robot.model, data)
    return data.site(TOOL).xpos, data.site(TOOL).xmat.reshape(3, 3)


def test_the_tool_is_where_the_drawing_says(sketch: Robot) -> None:
    # At zero the upper arm stands up and everything after it points forward.
    position, rotation = tool(sketch, np.zeros(5))
    assert position == pytest.approx([0.23, 0, 0.23], abs=1e-9)
    assert rotation[:, 2] == pytest.approx([1, 0, 0], abs=1e-9)
    assert abs(rotation[:, 1]) == pytest.approx([0, 1, 0], abs=1e-9)  # the fingers slide sideways

    position, rotation = tool(sketch, sketch.home)
    assert position == pytest.approx([0.13, 0, 0.13], abs=1e-9)
    assert rotation[:, 2] == pytest.approx([0, 0, -1], abs=1e-9)


def test_the_first_axis_is_at_the_origin_and_turns_left(sketch: Robot) -> None:
    position, _ = tool(sketch, np.radians([90, 0, 0, 0, 0]))
    assert position == pytest.approx([0, 0.23, 0.23], abs=1e-9)


def test_the_gripper_goes_from_0_to_1(sketch: Robot) -> None:
    assert [sketch.finger(x) for x in (0, 0.5, 1)] == pytest.approx([0, 0.015, 0.03])
    assert sketch.opening(sketch.finger(0.3)) == pytest.approx(0.3)


@pytest.mark.parametrize("leader", ["left_finger", "right_finger"])
def test_a_linked_finger_follows(tmp_path: Path, leader: str) -> None:
    robot = Robot.load(copy(tmp_path, ("joint: left_finger", f"joint: {leader}")))
    assert robot.qpos(robot.home, 1)[-2:] == pytest.approx([0.03, 0.03])


def test_the_arm_can_be_added_to_a_scene_twice(sketch: Robot) -> None:
    for _ in range(2):
        scene = mujoco.MjSpec()
        scene.worldbody.add_geom(name="table", type=mujoco.mjtGeom.mjGEOM_PLANE, size=[1, 1, 1])
        sketch.add_to(scene)
        assert scene.compile().site(TOOL).id >= 0


def copy(folder: Path, *changes: tuple[str, str], file: str = "profile.yaml") -> Path:
    """The sketch arm with something replaced in one of its files."""
    shutil.copytree(SKETCH.parent, folder, dirs_exist_ok=True)
    text = (folder / file).read_text()
    for old, new in changes:
        assert old in text
        text = text.replace(old, new)
    (folder / file).write_text(text)
    return folder / "profile.yaml"


@pytest.mark.parametrize(
    ("old", "new", "line", "problem", "fix"),
    [
        ("name: elbow", "name: elbo", 16, "no joint called `elbo`", "waist, shoulder, elbow"),
        ("tool_link: hand", "tool_link: tip", 10, "called `tip`", "hand"),
        ("file: arm.xml", "file: leg.xml", 9, "no such file", "leg.xml"),
        ("file: arm.xml", "file: profile.yaml", 9, "MuJoCo can't read", "URDF or MJCF"),
        ("[-60, 100]", "[-61, 100]", 15, "from -60 to 100 degrees", "Stay inside"),
        ("open_mm: 30", "open_mm: 33", 22, "from 0 to 32 mm", "Stay inside"),
        ("open_mm: 30\n  closed_mm: 0", "open_deg: 30\n  closed_deg: 0", 19, "in mm", "`open_mm`"),
        (
            "  - {name: roll, limits_deg: [-170, 170], max_speed_dps: 180}\n",
            "",
            13,
            "also has a joint called `roll`",
            "Add it",
        ),
    ],
)
def test_a_profile_that_does_not_match_its_geometry(
    tmp_path: Path, old: str, new: str, line: int, problem: str, fix: str
) -> None:
    with pytest.raises(FileError) as caught:
        Robot.load(copy(tmp_path, (old, new)))
    (found,) = caught.value.problems
    assert problem in found.problem
    assert fix in found.fix
    assert found.line == line


def test_joints_in_the_wrong_order(tmp_path: Path) -> None:
    swap = [("name: shoulder", "name: X"), ("name: elbow", "name: shoulder"), ("X", "elbow")]
    with pytest.raises(FileError, match="`shoulder` doesn't come after `elbow`"):
        Robot.load(copy(tmp_path, *swap, ("[-90, 100]", "[-60, 90]"), ("[-60, 100]", "[-60, 90]")))


def test_the_scene_decides_how_to_simulate(
    tmp_path: Path, recwarn: pytest.WarningsRecorder
) -> None:
    settings = ('<compiler angle="degree"/>', '<compiler angle="degree"/><option timestep="0.01"/>')
    robot = Robot.load(copy(tmp_path, settings, file="arm.xml"))
    scene = mujoco.MjSpec()
    scene.option.timestep = 0.004
    robot.add_to(scene)
    assert scene.compile().opt.timestep == 0.004
    assert not recwarn.list


def test_an_arm_that_mujoco_cannot_build(tmp_path: Path) -> None:
    broken = copy(tmp_path, ('size="0.045 0.02"', 'size="0 0"'), file="arm.xml")
    with pytest.raises(FileError, match="MuJoCo can't build this arm"):
        Robot.load(broken)
