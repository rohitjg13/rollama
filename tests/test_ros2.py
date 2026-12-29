"""What is special about an arm in ROS. That it is an arm like any other is in test_backends.py."""

import itertools
import json
import sys
import threading
from collections.abc import Iterator
from pathlib import Path

import numpy as np
import pytest
from ropaca_ros import driving, messages
from ropaca_ros.driving import Driving
from ropaca_ros.server import Server

from conftest import others_can_read
from ropaca import ros2
from ropaca.robot import Robot
from ropaca.ros2 import RosArm
from ropaca.safety import SafetyLayer, SafetyStop
from ropaca.types import TICK, Array, JointTargets, now
from rosarm import CYCLE, ArmInRos
from servos import RealClock

AWAY = np.radians([40, 10, -20, -15, 90])


@pytest.fixture
def arm(sketch: Robot) -> Iterator[ArmInRos]:
    arm = ArmInRos.like(sketch)
    yield arm
    arm.backend.disconnect()


def ready(arm: ArmInRos) -> SafetyLayer:
    layer = SafetyLayer(arm.backend, arm.robot)
    layer.connect()
    layer.enable()
    return layer


def go(layer: SafetyLayer, arm: ArmInRos, ticks: int, late: Array | None = None) -> None:
    """Towards AWAY at nearly full speed. Each command comes as `late` as it says, in seconds."""
    start, begun = arm.robot.home, arm.ros.clock()
    for i in range(ticks):
        due = begun + i * TICK + (0 if late is None else late[i])
        arm.ros.clock.sleep(max(0.0, due - arm.ros.clock()))
        part = 0.5 - 0.5 * np.cos(np.pi * min(1, i / 60))
        layer.send(JointTargets(start + part * AWAY, 0))
        layer.read()


def test_others_that_can_move_it(arm: ArmInRos) -> None:
    said: list[str] = []
    layer = SafetyLayer(arm.backend, arm.robot, on_event=said.append)
    arm.ros.others_there = ["/move_group"]
    layer.connect()
    layer.enable()
    go(layer, arm, 70)
    assert [text for text in said if "in ROS" in text] == [ros2.warning(["/move_group"])]
    assert "/move_group. ropaca can't prevent that" in said[0]
    arm.ros.others_there = ["/move_group", "/slider"]  # it comes while the arm moves
    layer.read()
    assert said[-1] == ros2.warning(["/move_group", "/slider"])


def test_the_arm_brakes_by_itself_if_nothing_more_comes(arm: ArmInRos) -> None:
    layer = ready(arm)
    go(layer, arm, 30)
    fast = np.max(abs(np.diff(arm.ros.told[-3:], axis=0))) / CYCLE
    assert fast > 0.5  # radians a second: it is in the middle of a movement
    arm.cable.broken = True  # ropaca is dead, or the bridge
    before = len(arm.ros.told)
    arm.ros.clock.sleep(1)
    arm.ros.catch_up()
    told = np.array(arm.ros.told[before - 20 :])[:, :5]
    assert np.ptp(told[-250:], axis=0) == pytest.approx(0, abs=1e-9)  # it has stood still for long
    assert np.max(abs(told[-1] - told[19])) > 0.01  # and it wasn't stopped with a jerk
    ticks = told[:: round(TICK / CYCLE)]
    assert (abs(np.diff(ticks, n=2, axis=0)) <= 1.5 * arm.robot.max_accel * TICK**2).all()


def test_commands_that_come_a_little_late_do_not_make_it_tremble(arm: ArmInRos) -> None:
    layer = ready(arm)
    late = np.random.default_rng(5).uniform(0, 0.012, 70)
    late[[20, 40]] = 0.05
    go(layer, arm, 70, late)
    told = np.array(arm.ros.told)[:, :5]
    # In one update of the controller, less than twice as far as at full speed.
    assert (abs(np.diff(told, axis=0)) <= 2 * arm.robot.max_speed * CYCLE).all()
    assert told[-1] == pytest.approx(arm.robot.home + AWAY, abs=1e-3)


def test_commands_that_have_piled_up_are_not_caught_up_on(arm: ArmInRos) -> None:
    """The bridge has hung for half a second, and then gets everything at once."""
    layer = ready(arm)
    go(layer, arm, 30)
    waiting, arm.cable.sendall = list[bytes](), lambda data: waiting.append(data)  # type: ignore[method-assign]
    step = arm.robot.home + 0.5 * AWAY
    for i in range(25):
        arm.backend.write(JointTargets(step + 0.01 * i * AWAY, 0))
    arm.ros.clock.sleep(0.5)
    arm.ros.catch_up()
    rests = arm.ros.target.copy()
    del arm.cable.sendall
    for data in waiting:
        arm.cable.sendall(data)
    arm.ros.clock.sleep(0.5)
    arm.ros.catch_up()
    assert (arm.ros.target == rests).all()
    with pytest.raises(SafetyStop, match="commands came too late, so the arm has stopped"):
        layer.read()


def test_it_goes_on_after_a_stop(arm: ArmInRos) -> None:
    layer = ready(arm)
    go(layer, arm, 30)
    layer.stop()
    arm.ros.catch_up()
    stood = arm.ros.target.copy()
    arm.ros.clock.sleep(5)
    layer.send(JointTargets(layer.read().joints, 0))
    arm.ros.clock.sleep(TICK)
    arm.ros.catch_up()
    assert arm.ros.target[:5] == pytest.approx(stood[:5], abs=0.03)


def test_nobody_says_where_the_arm_is(arm: ArmInRos) -> None:
    layer = ready(arm)
    go(layer, arm, 10)
    arm.ros.silent = True
    with pytest.raises(SafetyStop, match=r"ROS hasn't said for 0\.2 seconds where the arm is"):
        go(layer, arm, 40)


@pytest.mark.parametrize("kind", driving.GRIPPERS)
def test_the_gripper_goes_from_closed_to_open(arm: ArmInRos, kind: str) -> None:
    arm.ros.gripper_type = kind
    layer = ready(arm)
    for i in range(64):  # it is open after 60, and a gripper with actions hears of that in the end
        layer.send(JointTargets(arm.robot.home, min(1, i / 60)))
        arm.ros.clock.sleep(TICK)
        layer.read()
    layer.stop()
    arm.ros.clock.sleep(0.2)
    assert layer.read().gripper == pytest.approx(1, abs=0.01)
    assert arm.ros.position[-1] == pytest.approx(0.03, abs=1e-4)  # as its profile says, in metres
    assert (len(arm.ros.grips) > 5) == (kind != driving.TRAJECTORIES)
    assert all(b[0] - a[0] > 0.09 for a, b in itertools.pairwise(arm.ros.grips[:-1]))


def test_what_keeps_it_from_starting(sketch: Robot) -> None:
    arm = ArmInRos.like(sketch)
    arm.ros.active = False
    with pytest.raises(ValueError, match=r"arm isn't active\. `ros2 control set_controller_state"):
        arm.backend.connect()
    arm.ros.active = True
    arm.ros.joints[0] = "hip"
    with pytest.raises(ValueError, match=r"arm moves these joints: hip, .*expected: waist, "):
        arm.backend.connect()


def test_only_one_program_at_a_time(arm: ArmInRos, sketch: Robot) -> None:
    arm.backend.connect()
    other = ArmInRos.like(sketch)
    with pytest.raises(ValueError, match="Another program"):
        other.backend.connect()
    arm.backend.disconnect()
    other.backend.connect()
    other.backend.disconnect()


# --- With the bridge's real server, on a real connection ------------------------------------------


@pytest.fixture
def real(home: Path, sketch: Robot) -> Iterator[tuple[ArmInRos, Server]]:
    arm = ArmInRos.like(sketch, RealClock())
    with Server(lambda *_: Driving(arm.ros), "jazzy", home) as server:
        thread = threading.Thread(target=server.serve_forever, args=(0.02,), daemon=True)
        thread.start()
        yield arm, server
        server.shutdown()


@pytest.mark.skipif(sys.platform == "win32", reason="real arms are refused there")
def test_over_a_real_connection(
    real: tuple[ArmInRos, Server], home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(driving, "LATE", 10)  # this computer may be busy
    arm, _ = real
    assert not others_can_read(home / "bridge.json")
    backend = RosArm(arm.robot)
    try:
        assert "in ROS 2 Jazzy" in backend.connect().description
        backend.enable()
        took, begun = [], now()
        for i in range(20):
            arm.ros.clock.sleep(max(0.0, begun + i * TICK - now()))
            before = now()
            backend.write(JointTargets(arm.robot.home + 0.01 * i, 0))
            backend.read()
            took.append(now() - before)
        assert np.median(took) < TICK / 2  # the control loop needs the rest
        backend.stop("hold")
        arm.ros.clock.sleep(0.2)  # a real arm takes a moment too
        assert backend.read().joints == pytest.approx(arm.robot.home + 0.19, abs=0.05)
    finally:
        backend.disconnect()


@pytest.mark.parametrize("key", ["guessed", "gu\u00e9ssed"])
def test_who_does_not_know_the_key_gets_nothing(
    real: tuple[ArmInRos, Server], home: Path, key: str, capfd: pytest.CaptureFixture[str]
) -> None:
    there = json.loads((home / "bridge.json").read_text())
    (home / "bridge.json").write_text(json.dumps(there | {"key": key}))
    with pytest.raises(OSError, match="It has ended"):
        RosArm(real[0].robot).connect()
    assert capfd.readouterr().err == ""


def test_another_version(real: tuple[ArmInRos, Server], monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(messages, "VERSION", 2)
    with pytest.raises(ValueError, match="another version of ropaca"):
        RosArm(real[0].robot).connect()


def test_there_is_no_bridge(home: Path, sketch: Robot) -> None:
    arm = ArmInRos.like(sketch)
    with pytest.raises(OSError, match=r"isn't running.*`ros2 run ropaca_ros bridge`"):
        RosArm(arm.robot).connect()
    (home / "bridge.json").write_text('{"port": 9, "key": ""}')  # it crashed
    with pytest.raises(OSError, match="isn't running"):
        ros2.dial()
