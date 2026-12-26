"""Movements, judged only by where they say the arm is at each moment."""

import math

import numpy as np
import pytest

from rollama import frames
from rollama.kinematics import Kinematics, Motion, plan
from rollama.protocol import Pose
from rollama.robot import Robot
from rollama.types import TICK

PATHS = {
    "one swing": [[0, 0, 0, 90, 0], [60, 40, -20, 60, 90]],
    "sharp corners": [[0, 0, 0, 90, 0], [60, 0, 0, 90, 0], [60, 60, 0, 30, 0], [0, 60, 40, 30, 0]],
    "along the limits": [
        [0, 0, 0, 90, 0],
        [150, 100, -90, 0, 170],
        [100, 100, -90, 40, 170],
        [150, 60, -40, 120, -170],
    ],
}


@pytest.fixture(scope="module")
def arm(sketch: Robot) -> Kinematics:
    return Kinematics(sketch)


def used(arm: Kinematics, motion: Motion, every: float) -> list[float]:
    """The highest joint speed, joint acceleration and tool speed, as parts of the arm's limits."""
    robot = arm.robot
    joints = np.array([motion.at(time) for time in np.arange(0, motion.duration + every, every)])
    places = np.array([arm.tool(each).position for each in joints])
    speeds = np.diff(joints, axis=0) / every
    pushes = np.diff(speeds, axis=0) / every
    tool = np.linalg.norm(np.diff(places, axis=0), axis=1) / every
    return [
        float((np.abs(speeds) / robot.max_speed).max()),
        float((np.abs(pushes) / robot.max_accel).max()),
        float(tool.max() / robot.profile.limits.max_tool_speed_mps),
    ]


@pytest.mark.parametrize("speed", [0.1, 0.5, 1])
@pytest.mark.parametrize("path", PATHS.values(), ids=PATHS)
def test_a_movement_keeps_every_limit(
    arm: Kinematics, path: list[list[float]], speed: float
) -> None:
    postures = list(np.radians(path))
    motion = plan(arm, postures, speed)
    for every in (TICK, motion.duration / 4000):
        assert max(used(arm, motion, every)) <= speed
    # It isn't slower than it has to be either. One of the limits is what holds it back.
    assert max(used(arm, motion, motion.duration / 4000)) >= 0.95 * speed

    joints = np.array([motion.at(time) for time in np.linspace(0, motion.duration, 4001)])
    low, high = arm.robot.limits.T
    assert (low <= joints).all()
    assert (joints <= high).all()
    for posture in postures:
        assert np.abs(joints - posture).max(axis=1).min() < 0.005
    assert np.array_equal(motion.at(0), postures[0])
    assert np.array_equal(motion.at(motion.duration), postures[-1])
    assert np.array_equal(motion.at(motion.duration + 1), postures[-1])


def test_a_line_stays_straight_when_it_is_planned(arm: Kinematics) -> None:
    pose = Pose(position=(0.26, 0.05, 0.01), rotation=frames.pointing_down(0.3))
    grasp = arm.reach(pose, arm.robot.home)
    up = arm.line(grasp, pose.moved(z=0.06), tilt=math.radians(45), turn=math.pi)
    motion = plan(arm, up[::-1], 1)
    places = [arm.tool(motion.at(t)).position for t in np.arange(0, motion.duration, TICK / 4)]
    assert np.abs(np.array(places)[:, :2] - pose.position[:2]).max() < 0.0015
    assert max(used(arm, motion, TICK)) <= 1
    assert np.array_equal(motion.at(motion.duration), grasp)


def test_a_tiny_step_does_not_slow_down_everything(arm: Kinematics) -> None:
    a, b, c, _ = np.radians(PATHS["sharp corners"])
    aside = b + np.array([0, 0, 0, 0, 1e-5])
    assert plan(arm, [a, b, aside, c], 1).duration < 1.5 * plan(arm, [a, b, c], 1).duration


def test_a_movement_to_where_the_arm_is_takes_no_time(arm: Kinematics) -> None:
    home = arm.robot.home
    motion = plan(arm, [home, home, home], 0.5)
    assert motion.duration == 0
    assert np.array_equal(motion.at(0), home)
    assert np.array_equal(motion.at(1), home)


@pytest.mark.parametrize("speed", [0, -0.5, 1.01, math.nan])
def test_a_speed_that_makes_no_sense(arm: Kinematics, speed: float) -> None:
    with pytest.raises(ValueError, match="above 0 and at most 1"):
        plan(arm, [arm.robot.home, arm.robot.home + 0.1], speed)
