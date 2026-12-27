"""An arm made of hobby servos, driven by ropaca. At the other end is the firmware's own code."""

import itertools

import numpy as np
import pytest

from boards import BoardArm
from ropaca import firmware
from ropaca.firmware import FirmwareArm, Pulses
from ropaca.robot import Robot
from ropaca.safety import SafetyLayer, SafetyStop, State
from ropaca.types import TICK, JointTargets


@pytest.fixture
def arm(sketch: Robot) -> BoardArm:
    return BoardArm.like(sketch)


@pytest.fixture
def ready(arm: BoardArm) -> BoardArm:
    arm.backend.connect()
    arm.backend.enable()
    return arm


def go(arm: BoardArm, away: float, ticks: int = 25) -> None:
    for i in range(1, ticks + 1):
        arm.backend.write(JointTargets(arm.robot.home + away * i / ticks, 1))
        arm.board.clock.sleep(TICK)
        arm.backend.read()


def another(arm: BoardArm, pulses: Pulses | None = None) -> FirmwareArm:
    """The next program that uses the same board."""
    return FirmwareArm(
        arm.robot,
        "/dev/fake",
        pulses or arm.pulses,
        open_port=lambda name: arm.cable,
        clock=arm.board.clock,
    )


def test_one_servo_after_another_and_a_warning_before_each(arm: BoardArm) -> None:
    arm.backend.connect()
    asked: list[str] = []

    def before(part: str) -> None:
        on = [i for i in range(6) if arm.board.pulse(i)]
        assert on == list(range(len(asked)))
        asked.append(part)
        arm.board.clock.sleep(5)  # someone thinks about it, for longer than the board waits

    arm.backend.enable(before)
    assert asked == ["waist", "shoulder", "elbow", "wrist", "roll", "gripper"]
    state = arm.backend.read()
    assert state.estimated
    assert state.joints == pytest.approx(arm.robot.home, abs=0.005)
    assert not state.problems


def test_whoever_doesnt_want_the_next_one_stops_it(arm: BoardArm) -> None:
    layer = SafetyLayer(arm.backend, arm.robot)
    layer.connect()

    def before(part: str) -> None:
        if part == "elbow":
            raise SafetyStop("stopped_by_user", "You stopped it.")

    with pytest.raises(SafetyStop, match="You stopped it") as stopped:
        layer.enable(before)
    assert stopped.value.code == "stopped_by_user"
    assert layer.state is State.fault
    assert [bool(arm.board.pulse(i)) for i in range(6)] == [True, True, False, False, False, False]


def test_it_may_stand_still_for_as_long_as_it_likes(ready: BoardArm) -> None:
    ready.board.clock.sleep(60)
    assert not ready.backend.read().problems
    go(ready, 0.2)
    ready.backend.stop("hold")
    ready.board.clock.sleep(60)
    state = ready.backend.read()
    assert not state.problems
    assert state.joints == pytest.approx(ready.robot.home + 0.2, abs=0.01)


def test_the_next_program_takes_over_an_arm_that_holds_itself(ready: BoardArm) -> None:
    """Without letting it fall, and without a jump."""
    go(ready, 0.3)
    ready.backend.stop("hold")
    held = [ready.board.pulse(i) for i in range(6)]
    ready.cable.closed = False
    backend = another(ready)
    backend.connect()
    assert backend.read().joints == pytest.approx(ready.robot.home + 0.3, abs=0.01)
    asked: list[str] = []
    backend.enable(asked.append)
    assert not asked
    assert [ready.board.pulse(i) for i in range(6)] == held
    backend.write(JointTargets(ready.robot.home + 0.31, 1))
    ready.board.clock.sleep(0.1)
    assert backend.read().joints == pytest.approx(ready.robot.home + 0.31, abs=0.01)


def test_also_after_a_program_that_crashed(ready: BoardArm) -> None:
    go(ready, 0.3)
    ready.board.clock.sleep(10)
    backend = another(ready)
    backend.connect()
    state = backend.read()
    assert not state.problems
    assert state.joints == pytest.approx(ready.robot.home + 0.3, abs=0.02)


def test_new_settings_for_an_arm_that_holds_itself(ready: BoardArm) -> None:
    old = ready.pulses
    zeros = [old.zeros[0] + 20, *old.zeros[1:]]
    backend = another(ready, Pulses(zeros, old.per_radian, old.closed, old.open))
    with pytest.raises(ValueError, match=r"still on with other settings.* stop --release"):
        backend.connect()
    assert all(ready.board.pulse(i) for i in range(6))
    assert ready.cable.closed


def test_a_board_that_restarts_when_the_port_opens(arm: BoardArm) -> None:
    arm.cable.arrived = b"ets Jul 29 2019 12:21:46\r\n\r\nrst:0x1 (POWERON_RESET)\r\n" * 8 + b"\0"
    arm.cable.deaf_until = arm.board.clock() + 1.5
    arm.backend.connect()
    arm.backend.enable()
    go(arm, 0.1)


def test_no_board(arm: BoardArm) -> None:
    arm.cable.loses = lambda count: True
    before = arm.board.clock()
    with pytest.raises(OSError, match=r"doesn't answer.* flash"):
        arm.backend.connect()
    assert 2 < arm.board.clock() - before < 6
    assert arm.cable.closed


def test_firmware_that_is_too_old(arm: BoardArm, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(firmware, "OLDEST", (9, 1, 0))
    with pytest.raises(ValueError, match=r"too old: 0\.4\.0, .* needs 9\.1\.0\. .* flash. updates"):
        arm.backend.connect()


def test_every_fifth_message_gets_lost(arm: BoardArm) -> None:
    arm.cable.loses = lambda count: count % 5 == 0
    arm.backend.connect()
    arm.backend.enable()
    go(arm, 0.3, ticks=50)
    arm.backend.write(JointTargets(arm.robot.home + 0.3, 1))
    arm.backend.write(JointTargets(arm.robot.home + 0.3, 1))
    arm.board.clock.sleep(0.05)
    assert arm.backend.read().joints == pytest.approx(arm.robot.home + 0.3, abs=0.01)


def test_the_cable_is_pulled_out(ready: BoardArm) -> None:
    ready.backend.write(JointTargets(ready.robot.home + 0.02, 1))
    ready.cable.unplugged = True
    for call in (ready.backend.read, lambda: ready.backend.stop("hold")):
        with pytest.raises(OSError, match="broke off"):
            call()
    ready.board.clock.sleep(1)
    held = ready.board.pulse(0)
    ready.board.clock.sleep(1)
    assert ready.board.pulse(0) == held  # the board stopped by itself


def test_the_program_is_late(ready: BoardArm) -> None:
    go(ready, 0.1)
    ready.board.clock.sleep(0.4)
    assert "heard nothing" in ready.backend.read().problems[0]


def test_it_never_goes_on_by_itself_after_silence(ready: BoardArm) -> None:
    go(ready, 0.1)
    ready.board.clock.sleep(0.4)
    held = ready.board.pulse(0)
    ready.backend.write(JointTargets(ready.robot.home + 0.3, 1))
    ready.board.clock.sleep(0.1)
    assert ready.board.pulse(0) == held
    assert ready.backend.read().problems


def test_the_board_restarts_while_it_moves(ready: BoardArm) -> None:
    go(ready, 0.1)
    ready.board.restart()
    with pytest.raises(OSError, match="started anew"):
        ready.backend.read()


def test_the_servo_board_comes_loose(ready: BoardArm) -> None:
    go(ready, 0.1)
    ready.board.connect_servo_board(False)
    ready.backend.write(JointTargets(ready.robot.home, 0))  # only the gripper is on it
    ready.board.clock.sleep(0.03)
    assert "PCA9685" in ready.backend.read().problems[0]


def test_nothing_makes_a_servo_leave_its_range(ready: BoardArm) -> None:
    for far in (-9.0, 9.0):
        for _ in range(200):
            ready.backend.write(JointTargets(np.full(5, far), far))
            ready.board.clock.sleep(TICK)
            joints = ready.backend.read().joints
            assert (joints >= ready.robot.limits[:, 0] - 1e-3).all()
            assert (joints <= ready.robot.limits[:, 1] + 1e-3).all()


def test_the_board_knows_how_fast_a_joint_may_be(ready: BoardArm) -> None:
    """If the computer sends nonsense, the arm still doesn't whip around."""
    before = ready.backend.read().joints
    ready.backend.write(JointTargets(ready.robot.limits[:, 1], 1))
    ready.board.clock.sleep(0.2)
    turned = abs(ready.backend.read().joints - before)
    assert (turned <= ready.robot.max_speed * 1.5 * 0.23).all()
    assert (turned > 0).any()


def test_a_servo_that_cant_get_there(arm: BoardArm) -> None:
    old = arm.pulses
    with pytest.raises(ValueError, match=r"waist would need pulses from .* setup"):
        another(arm, Pulses([700, *old.zeros[1:]], old.per_radian, old.closed, old.open))


def test_a_tick_has_time_for_a_question_and_a_command(ready: BoardArm) -> None:
    start = ready.board.clock()
    for i in itertools.repeat(0, 50):
        ready.backend.write(JointTargets(ready.robot.home + i, 1))
        ready.backend.read()
    assert (ready.board.clock() - start) / 50 < 0.6 * TICK


def test_a_whole_movement_leaves_no_answer_behind(ready: BoardArm) -> None:
    for _ in range(700):  # the numbers of the messages begin again after 256
        ready.backend.write(JointTargets(ready.robot.home, 1))
        ready.board.clock.sleep(TICK)
        ready.backend.read()
    link = ready.backend._board
    assert len(link._sent) <= 1
    assert not link._received
