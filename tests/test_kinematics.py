"""Joint angles for a place. What they are worth is judged with MuJoCo alone."""

import itertools
import math
import os
import shutil
from pathlib import Path

import numpy as np
import pytest

from conftest import SKETCH
from rollama import frames
from rollama.kinematics import Kinematics, OutOfReach
from rollama.protocol import Pose
from rollama.robot import Robot
from rollama.types import Array
from test_robot import tool

ELBOW = '<joint name="elbow" axis="-1 0 0" range="-90 100"/>'
ROLL = '<joint name="roll" axis="0 1 0" range="-170 170"/>'
FINGER = '<joint name="left_finger" type="slide" axis="1 0 0" range="0 0.032" damping="5"/>'
TIE = '<joint joint1="right_finger" joint2="left_finger"/>'

# The sketch arm, and what to replace in its files to get other arms.
ARMS: dict[str, list[tuple[str, str]]] = {
    "five joints": [],
    "four joints": [
        (ROLL, ""),
        ("  - {name: roll, limits_deg: [-170, 170], max_speed_dps: 180}\n", ""),
    ],
    "six joints": [
        (ELBOW, ELBOW + '<joint name="twist" axis="0 1 0" range="-90 90"/>'),
        (
            "  - {name: wrist",
            "  - {name: twist, limits_deg: [-90, 90], max_speed_dps: 90}\n  - {name: wrist",
        ),
    ],
    "a finger that turns": [
        (FINGER, '<joint name="left_finger" axis="0 0 1" range="0 60"/>'),
        (TIE, ""),
        ('<joint name="right_finger" type="slide" axis="-1 0 0" range="0 0.032" damping="5"/>', ""),
        ("type: parallel", "type: pivot"),
        ("open_mm: 30\n  closed_mm: 0", "open_deg: 60\n  closed_deg: 0"),
    ],
    "a rod that keeps the forearm level": [
        (ELBOW, '<joint name="rod" axis="-1 0 0"/>' + ELBOW),
        (TIE, TIE + '<joint joint1="rod" joint2="shoulder" polycoef="0 -1 0 0 0"/>'),
    ],
}


def build(folder: Path, *changes: tuple[str, str]) -> Robot:
    """The sketch arm with something replaced, in whichever of its files has it."""
    shutil.copytree(SKETCH.parent, folder, dirs_exist_ok=True)
    for old, new in changes:
        (file,) = (file for file in folder.iterdir() if old in file.read_text())
        file.write_text(file.read_text().replace(old, new))
    return Robot.load(folder / SKETCH.name)


@pytest.fixture(scope="module")
def arm(sketch: Robot) -> Kinematics:
    return Kinematics(sketch)


def off(robot: Robot, joints: Array, pose: Pose) -> tuple[float, float, float]:
    """How far the tool is from a pose, in metres, radians of lean and radians of turn."""
    position, seen = tool(robot, joints)
    assert pose.rotation is not None
    wanted = frames.matrix(pose.rotation)
    x, y, _ = wanted.T @ seen[:, 1]
    lean = math.acos(min(1, float(wanted[:, 2] @ seen[:, 2])))
    return math.dist(position, pose.position), lean, abs(math.atan2(x, y))


def off_the_line(robot: Robot, way: list[Array], end: tuple[float, float, float]) -> float:
    """How far the tool strays from the straight line between these postures."""
    parts = np.linspace(0, 1, 11)[:, None]
    between = np.vstack([a + parts * (b - a) for a, b in itertools.pairwise(way)])
    places = np.array([tool(robot, joints)[0].copy() for joints in between]) - end
    line = places[0] / np.linalg.norm(places[0])
    return float(np.linalg.norm(places - np.outer(places @ line, line), axis=1).max())


def down(distance: float, height: float, heading: float = 0.4, turn: float = 0.8) -> Pose:
    position = (distance * math.cos(heading), distance * math.sin(heading), height)
    return Pose(position=position, rotation=frames.pointing_down(turn))


@pytest.mark.parametrize("changes", ARMS.values(), ids=ARMS)
def test_it_finds_its_way_back(tmp_path: Path, changes: list[tuple[str, str]]) -> None:
    robot = build(tmp_path, *changes)
    arm = Kinematics(robot)
    low, high = robot.limits.T
    chance = np.random.default_rng(0)
    for _ in range(100):
        # Now and then some joints are at their limits. Those postures are the hardest to find.
        joints = low + chance.uniform(-0.2, 1.2, len(low)).clip(0, 1) * (high - low)
        pose = arm.tool(joints)
        found = arm.reach(pose, robot.home)
        assert (low <= found).all()
        assert (found <= high).all()
        distance, lean, turn = off(robot, found, pose)
        assert distance <= 0.001
        assert max(lean, turn) <= math.radians(5)
        # An arm that is there already stays as it is.
        assert arm.reach(pose, joints) == pytest.approx(joints, abs=1e-6)


@pytest.mark.parametrize("distance", [0.362, 0.4, 2])
@pytest.mark.parametrize("rotation", [None, frames.pointing_down(0)])
def test_a_place_too_far_away(
    arm: Kinematics, distance: float, rotation: frames.Quaternion | None
) -> None:
    # The shoulder is 10 cm above the table, and the stretched arm is 36 cm long.
    for heading in np.radians([-120, 0, 75]):
        place = (distance * math.cos(heading), distance * math.sin(heading), 0.1)
        with pytest.raises(OutOfReach, match=r"^That place is \d+ mm too far away\.$") as caught:
            arm.reach(Pose(position=place, rotation=rotation), arm.robot.home)
        assert caught.value.distance == pytest.approx(distance - 0.36, abs=0.001)


@pytest.mark.parametrize(
    ("rotation", "problem"),
    [
        # Its wrist only bends up and down, so the hand can't lean to the side.
        (frames.from_rpy(math.radians(160), 0, 0), "lean 20 degrees"),
        # The last joint stops 10 degrees before half a turn.
        (frames.pointing_down(math.pi / 2), "be turned 10 degrees"),
    ],
)
def test_an_angle_it_cannot_take(
    arm: Kinematics, rotation: frames.Quaternion, problem: str
) -> None:
    pose, home = Pose(position=(0.2, 0, 0.05), rotation=rotation), arm.robot.home
    with pytest.raises(OutOfReach, match=f"can get there, but .* {problem}") as caught:
        arm.reach(pose, home)
    assert caught.value.distance <= 0.001
    allowed = math.radians(25)
    distance, lean, turn = off(arm.robot, arm.reach(pose, home, tilt=allowed, turn=allowed), pose)
    assert distance <= 0.001
    assert (lean, turn) == pytest.approx((caught.value.tilt, caught.value.turn), abs=0.01)


def test_a_turn_that_does_not_matter_is_not_in_the_way(tmp_path: Path) -> None:
    # Without its last joint this arm can't choose how its hand is turned.
    arm = Kinematics(build(tmp_path, *ARMS["four joints"]))
    low, high = arm.robot.limits.T
    chance = np.random.default_rng(1)
    refused = 0
    for _ in range(100):
        pose = arm.tool(chance.uniform(low, high))
        assert pose.rotation is not None
        turned = frames.matrix(frames.from_rpy(0, 0, chance.uniform(-math.pi, math.pi)))
        rotation = frames.quaternion(frames.matrix(pose.rotation) @ turned)
        try:
            arm.reach(Pose(position=pose.position, rotation=rotation), arm.robot.home, turn=math.pi)
        except OutOfReach:
            refused += 1
    assert refused <= 3  # there were 7 when the turn counted as much as the lean


def test_a_posture_that_hits_something_does_not_count(arm: Kinematics) -> None:
    pose, home = Pose(position=(0.2, 0, 0.1)), arm.robot.home
    first = arm.reach(pose, home)
    other = arm.reach(pose, home, clear=lambda joints: bool(abs(joints - first).max() > 0.1))
    assert abs(other - first).max() > 0.1
    assert arm.tool(other).position == pytest.approx(pose.position, abs=0.001)

    with pytest.raises(OutOfReach, match="can get there, but it would hit something") as caught:
        arm.reach(pose, home, clear=lambda joints: False)
    assert caught.value.distance <= 0.001
    with pytest.raises(OutOfReach, match="too far away"):  # that comes first
        arm.reach(Pose(position=(2, 0, 0.1)), home, clear=lambda joints: False)


def test_the_same_question_gets_the_same_answer(arm: Kinematics) -> None:
    fresh = Kinematics(arm.robot)
    for pose in (Pose(position=(0.1, 0.2, 0.2)), down(0.25, 0.01)):
        assert np.array_equal(arm.reach(pose, arm.robot.home), fresh.reach(pose, arm.robot.home))


@pytest.mark.parametrize("distance", [0.1, 0.2, 0.26])
def test_straight_up_from_a_grasp(arm: Kinematics, distance: float) -> None:
    grasp = arm.reach(down(distance, 0.01), arm.robot.home)
    above = down(distance, 0.07)
    way = arm.line(grasp, above, tilt=math.radians(45), turn=math.pi)
    assert np.array_equal(way[0], grasp)
    assert off(arm.robot, way[-1], above)[0] <= 0.001
    assert off_the_line(arm.robot, way, above.position) <= 0.001
    assert np.abs(np.diff(way, axis=0)).max() <= 0.2  # no jump to another way of holding itself


def test_a_line_close_past_the_first_axis(arm: Kinematics) -> None:
    # The first joint has to turn fast there, and more postures are needed.
    start = arm.reach(Pose(position=(0.03, -0.1, 0.2)), arm.robot.home)
    end = (0.03, 0.1, 0.2)
    way = arm.line(start, Pose(position=end), tilt=0, turn=0)
    assert np.abs(np.diff(way, axis=0)).max() <= 0.2
    assert off_the_line(arm.robot, way, end) <= 0.001


def test_a_line_on_an_arm_with_a_rod(tmp_path: Path) -> None:
    # MuJoCo sees one more joint in this arm than the profile has. A solver that doesn't expect it
    # to move still gets there, but it needs more postures and three times as long.
    arm = Kinematics(build(tmp_path, *ARMS["a rod that keeps the forearm level"]))
    grasp = arm.reach(down(0.2, 0.01), arm.robot.home)
    assert len(arm.line(grasp, down(0.2, 0.07), tilt=0.1, turn=0.1)) == 7


def test_a_straight_move_ends_at_the_angle_asked_for(arm: Kinematics) -> None:
    start = arm.reach(down(0.15, 0.1, heading=-0.6, turn=0), arm.robot.home)
    pose = down(0.25, 0.05, heading=0.5, turn=1)
    way = arm.line(start, pose, tilt=math.radians(2), turn=math.radians(2))
    distance, lean, turn = off(arm.robot, way[-1], pose)
    assert distance <= 0.001
    assert max(lean, turn) <= math.radians(2)
    assert off_the_line(arm.robot, way, pose.position) <= 0.001

    # From 26 cm away the hand can't go up without leaning, and here it may not.
    far = arm.reach(down(0.26, 0.01), arm.robot.home)
    with pytest.raises(OutOfReach, match="end of the line, but the gripper would lean"):
        arm.line(far, down(0.26, 0.07), tilt=math.radians(3), turn=math.pi)


def test_a_wrist_at_its_limit_turns_the_other_way_round(arm: Kinematics) -> None:
    # While the arm swings to the left, the hand keeps its angle. The short way for the wrist is
    # through the 20 degrees that it can't get to.
    start = arm.reach(down(0.2, 0.05, heading=-0.9, turn=math.pi / 2), arm.robot.home)
    pose = down(0.2, 0.05, heading=0.9, turn=math.pi / 2)
    way = arm.line(start, pose, tilt=math.radians(2), turn=math.radians(2))
    distance, lean, turn = off(arm.robot, way[-1], pose)
    assert distance <= 0.001
    assert max(lean, turn) <= math.radians(2)
    assert off_the_line(arm.robot, way, pose.position) <= 0.001
    assert np.abs(np.diff(way, axis=0)).max() <= 0.2


def test_a_line_without_an_angle_keeps_the_one_it_has(arm: Kinematics) -> None:
    pose = down(0.2, 0.02)
    end = pose.moved(x=-0.05, y=0.03, z=0.08)
    start = arm.reach(pose, arm.robot.home)
    way = arm.line(start, Pose(position=end.position), tilt=0.01, turn=0.01)
    assert max(off(arm.robot, way[-1], end)) <= 0.001


def test_a_line_that_the_arm_cannot_follow(arm: Kinematics) -> None:
    start = arm.reach(down(0.2, 0.1), arm.robot.home)
    outside = down(0.5, 0.1)
    with pytest.raises(OutOfReach, match=r"It stops 14\d mm before its end") as caught:
        arm.line(start, outside, tilt=math.pi, turn=math.pi)
    assert caught.value.distance == pytest.approx(0.14, abs=0.005)

    def low(joints: Array) -> bool:
        return arm.tool(joints).position[2] < 0.13

    with pytest.raises(OutOfReach, match="hit something on the way"):
        arm.line(start, down(0.2, 0.15), tilt=0.1, turn=0.1, clear=low)


def test_the_furthest_it_can_get(arm: Kinematics, tmp_path: Path) -> None:
    assert arm.furthest() == pytest.approx(0.36, abs=0.0005)
    # This elbow can't straighten, so the forearm stays square to the upper arm.
    stiff = build(tmp_path, ("elbow, limits_deg: [-90, 100]", "elbow, limits_deg: [0, 100]"))
    assert Kinematics(stiff).furthest() == pytest.approx(math.sqrt(2) * 0.13 + 0.1, abs=0.0005)


# A real arm. Its model isn't in this repository, so say where so101.xml is to run this one.
SO101 = os.environ.get("ROLLAMA_SO101", "")
SO101_PROFILE = """\
schema_version: 1
model: so101
profile_version: 1.0.0
display_name: SO-101
author: rollama
license: Apache-2.0
controller: {backend: sim}
geometry:
  file: model/so101.xml
  tool_link: gripperframe
  base_offset: {xyz_mm: [-38.84, 0, 2.4]}
  tool_offset: {xyz_mm: [5.09, 0.08, -19.03], rpy_deg: [90, 0, 90]}
joints:
  - {name: shoulder_pan, limits_deg: [-109, 109], max_speed_dps: 120}
  - {name: shoulder_lift, limits_deg: [-99, 99], home_deg: -57.3, max_speed_dps: 120}
  - {name: elbow_flex, limits_deg: [-96, 96], home_deg: 34.4, max_speed_dps: 120}
  - {name: wrist_flex, limits_deg: [-94, 94], home_deg: 68.75, max_speed_dps: 120}
  - {name: wrist_roll, limits_deg: [-157, 162], home_deg: 2.79, max_speed_dps: 120}
gripper: {type: pivot, joint: gripper, open_deg: 90, closed_deg: -9, max_opening_mm: 70}
limits:
  payload_g: 100
  payload_source: estimated
  max_tool_speed_mps: 0.4
  workspace_mm: {min: [0, -400, 0], max: [450, 400, 400]}
stop_mode: hold
"""


@pytest.mark.skipif(not SO101, reason="ROLLAMA_SO101 doesn't say where so101.xml is")
def test_the_so101_grasps_things_on_the_table(tmp_path: Path) -> None:
    (tmp_path / "model").symlink_to(Path(SO101).parent)
    (tmp_path / "profile.yaml").write_text(SO101_PROFILE)
    robot = Robot.load(tmp_path / "profile.yaml")
    arm = Kinematics(robot)
    chance = np.random.default_rng(0)
    for _ in range(200):
        distance, heading = chance.uniform(0.12, 0.28), math.radians(chance.uniform(-60, 60))
        # Its wrist can't take every turn, but these it can.
        turn = heading + math.radians(chance.uniform(-80, 80))
        pose = down(distance, 0.0125, heading, turn)
        joints = arm.reach(pose, robot.home)
        missing, lean, turn = off(robot, joints, pose)
        assert missing <= 0.001
        assert max(lean, turn) <= math.radians(5)
        way = arm.line(joints, pose.moved(z=0.06), tilt=math.radians(45), turn=math.pi)
        assert off_the_line(robot, way, pose.moved(z=0.06).position) <= 0.001
