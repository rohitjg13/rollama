"""An arm made of servos, when things go wrong. That it moves at all is in test_backends.py."""

import os
from collections.abc import Callable
from dataclasses import replace

import numpy as np
import pytest
from hypothesis import given
from hypothesis import strategies as st

from conftest import at_a_port
from ropaca.robot import Robot
from ropaca.safety import SafetyLayer, SafetyStop
from ropaca.serial_bus import SerialBus, bus
from ropaca.types import TICK, JointTargets
from servos import (
    EVERYONE,
    HEAT,
    MODE,
    OFFSET,
    PLACE,
    SPEED,
    STATUS,
    SYNC_WRITE,
    TARGET,
    TORQUE,
    TURN,
    VOLTAGE,
    ServoArm,
)

GRIPPER = 6
# What the control loop puts up with, in seconds, before it says that the computer is too slow.
SOON = 0.1


@pytest.fixture
def arm(sketch: Robot) -> ServoArm:
    return ServoArm.like(sketch)


@pytest.fixture
def backend(arm: ServoArm) -> SerialBus:
    backend = backend_for(arm)
    backend.connect()
    backend.enable()
    return backend


def backend_for(arm: ServoArm) -> SerialBus:
    return SerialBus(
        arm.robot,
        "/dev/fake",
        arm.encoders,
        open_port=lambda name: arm.servos,
        clock=arm.servos.clock,
    )


def swing(backend: SerialBus, arm: ServoArm, ticks: int = 100) -> None:
    """There and back, and check in every tick that it follows."""
    home = arm.robot.home
    for part in (1 - np.cos(np.linspace(0, 2 * np.pi, ticks))) / 2:
        backend.write(JointTargets(home + 0.5 * part, part))
        arm.servos.clock.sleep(TICK)
        assert backend.read().joints == pytest.approx(home + 0.5 * part, abs=0.1)
    assert backend.read().joints == pytest.approx(home, abs=0.02)


# --- Switching on -----------------------------------------------------------------------------


def test_no_servo_may_move_before_it_has_confirmed_its_target(arm: ServoArm) -> None:
    """A servo that was just switched on wants to go to 0. It would hit the table on its way."""
    backend = backend_for(arm)
    backend.connect()
    arm.servos.lose = lambda message: message[4] == SYNC_WRITE and message[5] != TORQUE
    with pytest.raises(OSError, match="None of the arm's servos answers"):
        backend.enable()
    assert not any(servo[TORQUE, 1] for servo in arm.servos.servos.values())


def test_a_servo_that_says_something_wrong_while_it_is_switched_on(arm: ServoArm) -> None:
    """Its checksum is right, and still the arm must not jump to where it never was."""
    backend, spoilt = backend_for(arm), list[bytes]()
    backend.connect()

    def spoil(message: bytes) -> bytes:
        if message[2] != 2 or spoilt:
            return message
        spoilt.append(message)
        body = bytes([*message[2:6], message[6] ^ 2, *message[7:-1]])
        return b"\xff\xff" + body + bytes([~sum(body) & 0xFF])

    arm.servos.spoil = spoil
    with pytest.raises(ValueError, match="shoulder servo said two different things"):
        backend.enable()
    assert spoilt
    assert not any(servo[TORQUE, 1] for servo in arm.servos.servos.values())


def test_each_servo_limits_its_own_speed(arm: ServoArm, backend: SerialBus) -> None:
    allowed = [servo[SPEED, 2] / TURN * 2 * np.pi for servo in arm.servos.servos.values()]
    assert allowed[:5] == pytest.approx(1.5 * arm.robot.max_speed, rel=0.01)
    assert arm.servos[GRIPPER][SPEED, 2] == 1.5 * 1200 / 0.8


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (lambda arm: arm.servos.servos.pop(3), r"The elbow servo \(ID 3\) doesn't answer"),
        (
            lambda arm: arm.servos.silent.update((3, 4, 5)),
            r"The elbow servo \(ID 3\), the wrist servo \(ID 4\) and the roll servo \(ID 5\) don't",
        ),
        (lambda arm: arm.servos.silent.update(range(7)), "Is its power on"),
        (lambda arm: arm.servos[2].registers.__setitem__(3, 5), "isn't a STS3215"),
        (lambda arm: arm.servos[2].save(MODE, b"\x01"), "turn round and round"),
        (lambda arm: arm.servos[1].save(OFFSET, b"\x00\x00"), "waist servo counts past its end"),
        # Another program has set it up, it is a new one, or it may turn round and round.
        (lambda arm: arm.servos[3].limit(2048, 3000), r"elbow servo \(ID 3\) doesn't have the lim"),
        (lambda arm: arm.servos[3].limit(0, 4095), "Either it is a new one, or another program"),
        (lambda arm: arm.servos[3].limit(0, 0), "or this is another arm"),
    ],
)
def test_an_arm_that_is_not_as_expected(
    arm: ServoArm, change: Callable[[ServoArm], object], message: str
) -> None:
    change(arm)
    backend = backend_for(arm)
    with pytest.raises((OSError, ValueError), match=message):
        backend.connect()
    assert arm.servos.closed  # or not even this program could try again
    backend.disconnect()


@given(
    zero=st.integers(0, TURN - 1),
    offset=st.integers(-2047, 2047),
    part=st.floats(0, 1),
)
def test_any_encoder_with_any_offset(sketch: Robot, zero: int, offset: int, part: float) -> None:
    """Either ropaca knows where the joint is and turns it the right way, or it refuses."""
    arm = ServoArm.like(sketch)
    arm.encoders = replace(arm.encoders, zeros=(zero, *arm.encoders.zeros[1:]))
    low, high = arm.robot.limits[0] / (2 * np.pi) * TURN
    servo = arm.servos[1]
    servo.place = zero + low + part * (high - low)
    servo.save(OFFSET, (abs(offset) | (0x800 if offset < 0 else 0)).to_bytes(2, "little"))
    servo.move(0)
    backend = backend_for(arm)
    first, last = (zero + low - offset) // TURN, (zero + high - offset) // TURN
    lowest, highest = int(zero + low - offset) % TURN, int(zero + high - offset) % TURN + 1
    servo.limit(lowest, min(highest, TURN - 1))
    if first != last:
        with pytest.raises(ValueError, match=r"ropaca setup. again"):
            backend.connect()
        return
    backend.connect()
    step = 2 * np.pi / TURN
    start = arm.robot.limits[0] @ [1 - part, part]
    assert backend.read().joints[0] == pytest.approx(start, abs=1.5 * step)
    backend.enable()
    goal = JointTargets(np.array([arm.robot.limits[0].mean(), *arm.robot.home[1:]]), 0)
    before = abs(start - goal.joints[0])
    for _ in range(300):
        backend.write(goal)
        arm.servos.clock.sleep(TICK)
        missing = abs(backend.read().joints[0] - goal.joints[0])
        assert missing <= before + 2 * step  # it never goes the long way round
        before = missing
    assert before < 0.03


# --- A bad cable ------------------------------------------------------------------------------


def test_a_cable_that_loses_messages(arm: ServoArm, backend: SerialBus) -> None:
    chance = np.random.default_rng(1)
    arm.servos.lose = lambda message: chance.random() < 0.02
    swing(backend, arm, ticks=300)
    backend.stop("release")


def test_a_cable_that_spoils_messages(arm: ServoArm, backend: SerialBus) -> None:
    chance = np.random.default_rng(2)

    def spoil(message: bytes) -> bytes:
        if chance.random() > 0.02:
            return message
        at = int(chance.integers(len(message)))
        return message[:at] + chance.bytes(3) + message[at + 1 :]

    arm.servos.spoil = spoil
    swing(backend, arm, ticks=300)


def test_slow_answers(arm: ServoArm, backend: SerialBus) -> None:
    arm.servos.late = 0.016  # as some USB adapters are
    swing(backend, arm)


def test_an_old_answer_is_not_taken_for_a_new_one(arm: ServoArm, backend: SerialBus) -> None:
    """The arm moves. If an answer that is 40 ms late counted, its places would be wrong."""
    for late in (0.0002, 0.04, 0.0002, 0.04, 0.0002):
        arm.servos.late = late
        backend.write(JointTargets(arm.robot.home + 0.5, 1))
        try:
            state = backend.read()
        except OSError:
            assert late > bus.PATIENCE
            continue
        assert late < bus.PATIENCE
        there = arm.servos[1].place
        assert state.joints[0] == pytest.approx((there - 300) / TURN * 2 * np.pi, abs=0.01)


@pytest.mark.parametrize("trouble", ["silent", "late"])
def test_nothing_waits_for_long(arm: ServoArm, backend: SerialBus, trouble: str) -> None:
    if trouble == "silent":
        arm.servos.silent.update(range(1, 7))
    else:
        arm.servos.late = 0.05
    clock = arm.servos.clock
    calls: list[Callable[[], object]] = [
        backend.read,
        backend.enable,
        lambda: backend.stop("hold"),
        lambda: backend.stop("release"),
    ]
    for call in calls:
        start = clock()
        with pytest.raises(OSError, match="None of the arm's servos answers"):
            call()
        assert clock() - start < SOON


def test_an_unplugged_cable(arm: ServoArm, backend: SerialBus) -> None:
    arm.servos.unplugged = True
    calls: list[Callable[[], object]] = [
        backend.read,
        lambda: backend.write(JointTargets(arm.robot.home, 0)),
        lambda: backend.stop("hold"),
    ]
    for call in calls:
        with pytest.raises(OSError, match="USB cable may be loose"):
            call()
    backend.disconnect()


@pytest.mark.parametrize("mode", ["hold", "release"])
@pytest.mark.parametrize("silent", range(1, 7))
def test_a_stop_reaches_all_who_still_listen(
    arm: ServoArm, backend: SerialBus, silent: int, mode: str
) -> None:
    for _ in range(20):
        backend.write(JointTargets(arm.robot.home + 0.5, 1))
        arm.servos.clock.sleep(TICK / 4)
    arm.servos.silent.add(silent)
    with pytest.raises(OSError, match=rf"\(ID {silent}\) doesn't answer"):
        backend.stop("hold" if mode == "hold" else "release")
    for number, servo in arm.servos.servos.items():
        if number != silent and mode == "hold":
            # No further back than it got while the silent one still had time to answer.
            assert abs(servo[TARGET, 2] - servo[PLACE, 2]) < bus.PATIENCE * servo[SPEED, 2] * 1.1
        elif number != silent:
            assert servo[TORQUE, 1] == 0


def test_a_stop_that_gets_lost_is_sent_again(arm: ServoArm, backend: SerialBus) -> None:
    lost: list[bytes] = []

    def lose(message: bytes) -> bool:
        if message[4] == SYNC_WRITE and not lost:
            lost.append(message)
            return True
        return False

    for _ in range(10):
        backend.write(JointTargets(arm.robot.home + 0.5, 1))
    arm.servos.lose = lose
    backend.stop("hold")
    assert lost
    before = [servo.place for servo in arm.servos.servos.values()]
    arm.servos.clock.sleep(1)
    arm.servos.pass_time()
    after = [servo.place for servo in arm.servos.servos.values()]
    assert after == pytest.approx(before, abs=70)
    assert all(abs(servo[TARGET, 2] - servo[PLACE, 2]) < 3 for servo in arm.servos.servos.values())


# --- What the servos themselves complain about ------------------------------------------------


@pytest.mark.parametrize(
    ("bit", "register", "value", "problem"),
    [
        (0b000001, VOLTAGE, 52, "the elbow servo gets 5.2 V, which is too much or too little"),
        (0b000010, HEAT, 31, "the elbow servo can't tell where it is"),
        (0b000100, HEAT, 71, "the elbow servo is too hot (71 °C)"),
        (0b001000, HEAT, 31, "the elbow servo draws too much current"),
        (0b100000, HEAT, 31, "the elbow servo has to work too hard"),
    ],
)
def test_complaints(
    arm: ServoArm, backend: SerialBus, bit: int, register: int, value: int, problem: str
) -> None:
    arm.servos[3][STATUS, 1], arm.servos[3][register, 1] = bit, value
    assert backend.read().problems == (problem,)


def test_a_gripper_that_holds_something_is_no_problem(arm: ServoArm, backend: SerialBus) -> None:
    arm.servos[GRIPPER][STATUS, 1] = 0b100000
    arm.servos[GRIPPER].stuck = True
    for _ in range(20):
        backend.write(JointTargets(arm.robot.home, 1))
        arm.servos.clock.sleep(TICK)
    state = backend.read()
    assert not state.problems
    assert state.gripper < 0.1
    assert state.load is not None
    assert state.load[-1] == 1
    assert max(state.load[:-1]) < 0.1


def test_a_dip_in_the_voltage(arm: ServoArm, sketch: Robot) -> None:
    """The servo starts again. It has forgotten everything, and must not move until it is told."""
    layer = SafetyLayer(backend_for(arm), arm.robot)
    layer.connect()
    layer.enable()
    home = JointTargets(arm.robot.home, 0)
    layer.send(home)
    arm.servos[2].restart()
    before = arm.servos[2].place
    with pytest.raises(SafetyStop, match="the shoulder servo has switched itself off"):
        layer.read()
    with pytest.raises(SafetyStop):
        layer.send(home)
    arm.servos.clock.sleep(1)
    arm.servos.pass_time()
    assert arm.servos[2].place == before


# --- A real serial port -----------------------------------------------------------------------


def test_through_a_real_port(plugged_in: tuple[str, ServoArm]) -> None:
    name, arm = plugged_in
    backend = SerialBus(arm.robot, name, arm.encoders)
    assert backend.connect().description == f"SO-101 on {name}"
    with pytest.raises(OSError, match="Another program is using the arm"):
        SerialBus(arm.robot, name, arm.encoders).connect()
    backend.enable()
    goal = JointTargets(arm.robot.home + 0.2, 1)
    for _ in range(25):
        backend.write(goal)
        arm.servos.clock.sleep(TICK)
    assert backend.read().joints == pytest.approx(goal.joints, abs=0.02)
    backend.stop("release")
    backend.disconnect()


def test_a_short_pause_of_the_computer_is_no_broken_cable(monkeypatch: pytest.MonkeyPatch) -> None:
    write, clock = os.write, [0.0]

    def slowly(to: int, data: bytes) -> int:
        count = write(to, data)
        if data == b"hello":
            clock[0] += 0.04
        return count

    with at_a_port(lambda data: b"") as name:
        port = bus.open_port(name, 115200)
        monkeypatch.setattr(os, "write", slowly)
        # Not the real clock, or a computer that is busy right now would fail this.
        monkeypatch.setattr("serial.serialutil.Timeout.TIME", staticmethod(lambda: clock[0]))
        port.write(b"hello")
        port.close()


def test_a_port_that_is_not_there() -> None:
    with pytest.raises(OSError, match="There is no arm on /dev/nothing"):
        bus.open_port("/dev/nothing")


def test_the_messages_are_those_of_the_documents() -> None:
    """https://docs.waveshare.com/Servo_Communication_Protocol, sections 4.1, 4.6 and 4.7."""
    everyone = bytes.fromhex("01 00 08 00 00 E8 03 02 00 08 00 00 E8 03".replace(" ", ""))
    assert bus._message(1, bus.PING).hex(" ") == "ff ff 01 02 01 fb"
    ask = bus._message(EVERYONE, bus.SYNC_READ, bytes([0x38, 8, 1, 2]))
    assert ask.hex(" ") == "ff ff fe 06 82 38 08 01 02 36"
    four = b"".join(bytes([i]) + everyone[1:7] for i in range(1, 5))
    tell = bus._message(EVERYONE, bus.SYNC_WRITE, bytes([0x2A, 6]) + four)
    assert tell.hex(" ").startswith("ff ff fe 20 83 2a 06 01 00 08 00 00 e8 03 02")
    assert tell[-1] == 0x58
