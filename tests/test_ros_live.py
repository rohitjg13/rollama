"""An arm in real ROS, with real controllers. Only its motors are played, or simulated.

This needs `ros/try/start.sh`, and ROPACA_HOME has to be the same for both. CI does that in the
containers of both ROS versions. Then ROPACA_ROS says that it is there.
"""

import os
import shutil
import threading
import time
from collections.abc import Callable, Iterable, Iterator

import numpy as np
import pytest

from ropaca import library, recorder
from ropaca.robot import Robot
from ropaca.ros2 import RosArm, warning
from ropaca.safety import SafetyLayer
from ropaca.types import TICK, Array, JointTargets, now
from rosarm import ArmInRos
from terminal import Terminal
from test_ros_setup import set_up

pytestmark = [
    pytest.mark.skipif("ROPACA_ROS" not in os.environ, reason="ROS isn't running"),
    pytest.mark.keeps_time,
]

AWAY = np.radians([40, 10, -20, -15, 90])


@pytest.fixture
def robot(sketch: Robot) -> Robot:
    return ArmInRos.like(sketch).robot  # the same one, with the names of the controllers


@pytest.fixture
def layer(robot: Robot) -> Iterator[SafetyLayer]:
    layer = SafetyLayer(RosArm(robot), robot)
    info = layer.connect()
    assert info.simulated  # the bridge has noticed that its motors aren't real
    layer.enable()
    go(layer, layer.read().joints, robot.home)
    yield layer
    layer.disconnect()


def follow(layer: SafetyLayer, commands: Iterable[JointTargets]) -> Array:
    """One in every tick. Returns when the arm was where: a time and its joints in each row."""
    seen, begun = [], now()
    for i, command in enumerate(commands):
        time.sleep(max(0.0, begun + i * TICK - now()))
        layer.send(command)
        state = layer.read()
        seen.append([state.time, *state.joints])
    return np.array(seen)


def go(layer: SafetyLayer, start: Array, goal: Array, part: float = 1) -> Array:
    """Smoothly and at nearly full speed, or only the first `part` of the way."""
    ticks = max(2, round(max(abs(goal - start)) * 1.6 / 2 / TICK))
    shares = 0.5 - 0.5 * np.cos(np.pi * np.arange(1, ticks + 1) / ticks)
    wanted = [*shares[: round(ticks * part)], *([1.0] * 10 if part == 1 else [])]
    return follow(layer, [JointTargets(start + share * (goal - start), 0) for share in wanted])


def test_it_goes_there_smoothly_and_back(layer: SafetyLayer, robot: Robot) -> None:
    there = robot.home + AWAY
    seen = go(layer, robot.home, there)
    assert layer.read().joints == pytest.approx(there, abs=0.005)
    # Over eight ticks, because ROS only says every 10 ms where the arm is.
    speeds = (seen[8:, 1:] - seen[:-8, 1:]) / (seen[8:, :1] - seen[:-8, :1])
    assert (abs(speeds) < 1.1 * robot.max_speed).all()
    # It never slows down in the middle, as it would if each command began at the last reading.
    middle = speeds[len(speeds) // 3 : len(speeds) // 2, 4]
    assert middle.min() > 0.8 * middle.max()
    go(layer, there, robot.home)
    assert layer.read().joints == pytest.approx(robot.home, abs=0.005)


def test_it_stands_still_if_ropaca_dies(robot: Robot) -> None:
    backend = RosArm(robot)
    layer = SafetyLayer(backend, robot)
    layer.connect()
    layer.enable()
    go(layer, layer.read().joints, robot.home)
    go(layer, robot.home, robot.home + AWAY, part=0.5)
    last = backend.read().joints
    backend.disconnect()  # in the middle of the movement, and without a stop
    threading.Event().wait(0.6)
    after = RosArm(robot)
    after.connect()
    try:
        rests = after.read().joints
        assert 0.01 < max(abs(rests - last)) < 0.4  # it braked, and didn't stop with a jerk
        assert max(abs(rests - robot.home - AWAY)) > 0.3  # nor did it go on
        threading.Event().wait(0.3)
        assert after.read().joints == pytest.approx(rests, abs=1e-6)
    finally:
        after.disconnect()


def test_others_that_can_move_it(robot: Robot) -> None:
    """ros/try/other.py has a client for one controller's action, and publishes for the other."""
    arm = RosArm(robot)
    arm.connect()
    try:
        assert arm.read().notes == (warning(["/some_planner", "/some_slider"]),)
    finally:
        arm.disconnect()


def test_a_stop_and_going_on(layer: SafetyLayer, robot: Robot) -> None:
    go(layer, robot.home, robot.home + AWAY, part=0.5)
    layer.stop()
    stands = layer.read().joints
    threading.Event().wait(0.3)
    assert layer.read().joints == pytest.approx(stands, abs=0.02)
    go(layer, layer.read().joints, robot.home)
    assert layer.read().joints == pytest.approx(robot.home, abs=0.005)


def test_from_the_setup_to_a_skill(start: Callable[..., Terminal]) -> None:
    """All that the profile says comes from ROS, or from someone who agreed to a suggestion."""
    shutil.rmtree(library.own_arms() / "live-test", ignore_errors=True)
    terminal = set_up(start, ("What do you want to call the arm?", "live-test"))
    assert terminal.ends() == 0, terminal.shown
    program = start("run", "wave", "--times", "1")
    program.until('Type "go"')
    assert "ROS only simulates it" in program.shown
    program.type("go\n")
    assert program.ends(60) == 0, program.shown
    run = next(iter(recorder.newest()))
    assert run.arm == "live-test"
    assert run.simulated
    assert run.result
    assert run.result.success, run.result.message


def test_the_gripper(layer: SafetyLayer, robot: Robot) -> None:
    openings = (*np.linspace(0, 1, 60), *np.ones(10))
    follow(layer, [JointTargets(robot.home, float(opening)) for opening in openings])
    assert layer.read().gripper == pytest.approx(1, abs=0.02)
