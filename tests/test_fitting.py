"""Getting to know an arm that a person moves by hand."""

import numpy as np
import pytest

from ropaca import library
from ropaca.serial_bus import SerialBus
from ropaca.serial_bus.fitting import Fitting
from servos import HIGHEST, ID, LOCK, LOWEST, OFFSET, TORQUE, ServoArm, steps


@pytest.fixture
def arm() -> ServoArm:
    return ServoArm.of(library.arm("so101"))


def fitting(arm: ServoArm) -> Fitting:
    return Fitting(arm.robot, "a port", open_port=lambda name: arm.servos, clock=arm.servos.clock)


def turn(arm: ServoArm, fits: Fitting, number: int, to: float) -> None:
    """By hand, to a place in steps."""
    servo = arm.servos[number]
    for place in np.linspace(servo.place, to, 20):
        servo.place = place
        servo.move(0)
        fits.look()


def move_everything(arm: ServoArm, fits: Fitting, missing: float = 0) -> None:
    """From end to end. `missing` is how much less far this arm turns than its model, in degrees
    at each end."""
    for i, joint in enumerate(arm.robot.profile.joints):
        zero = arm.encoders.zeros[i]
        for end in joint.limits:
            shorter = end - np.sign(end) * np.radians(missing)
            turn(arm, fits, i + 1, zero + steps(shorter))
        turn(arm, fits, i + 1, zero)
        if fits.joints[i].by_eye:
            fits.joints[i].marked = fits.joints[i].now
    turn(arm, fits, 6, arm.encoders.closed - 1200)  # further than the model's
    turn(arm, fits, 6, arm.encoders.closed)


def test_the_zero_points(arm: ServoArm) -> None:
    for servo in arm.servos.servos.values():
        servo.save(OFFSET, b"\x00\x00")  # so some of them count past their end on the way
    arm.servos[3].write(TORQUE, b"\x01")
    fits = fitting(arm)
    assert fits.missing() == []
    assert fits.begin() == pytest.approx(12.1)
    assert not any(servo[TORQUE, 1] for servo in arm.servos.servos.values())
    move_everything(arm, fits, missing=3)

    assert [part.name for part in fits.joints if part.by_eye] == ["wrist roll"]
    assert all(0.95 < part.turned < 1 for part in fits.joints[:4])
    found = fits.encoders()
    assert list(found.zeros) == pytest.approx(arm.encoders.zeros, abs=1)
    assert found.closed == arm.encoders.closed
    opens = 50  # degrees, in the profile
    assert found.closed - found.open == pytest.approx(steps(np.radians(opens)), abs=1)
    assert fits.angles(found) == pytest.approx(np.zeros(5), abs=0.002)

    ends = fits.ends(found)
    assert ends["shoulder_pan"] == pytest.approx((-105, 105), abs=0.1)  # 1 degree less than it can
    assert ends["wrist_roll"] == (-156, 162)

    fits.save(found, ends)
    for servo in arm.servos.servos.values():
        assert servo[LOCK, 1] == 1
        assert 0 <= servo[LOWEST, 2] < servo[HIGHEST, 2] <= 4095
        servo.restart()  # it still knows after the power was off
        servo.move(0)
    turned = np.radians(ends["shoulder_pan"][1])
    turn(arm, fits, 1, arm.encoders.zeros[0] + steps(turned))
    assert fits.angles(found)[0] == pytest.approx(turned, abs=0.002)

    backend = SerialBus(
        arm.robot, "a port", found, open_port=lambda name: arm.servos, clock=arm.servos.clock
    )
    backend.connect()  # checks that no servo counts past its end
    assert backend.read().joints[0] == pytest.approx(turned, abs=0.002)


@pytest.mark.parametrize("reverse", [False, True])
def test_an_arm_with_servos_that_count_backwards(reverse: bool) -> None:
    arm = ServoArm.of(library.arm("so101"))
    profile = arm.robot.profile
    joints = tuple(joint.model_copy(update={"reversed": reverse}) for joint in profile.joints)
    arm.robot.profile = profile.model_copy(update={"joints": joints})
    fits = fitting(arm)
    fits.begin()
    sign = -1 if reverse else 1
    zero = arm.encoders.zeros[0]
    turn(arm, fits, 1, zero + 1000)
    turn(arm, fits, 1, zero - 1000)
    turn(arm, fits, 1, zero + 100)
    turn(arm, fits, 6, arm.encoders.closed - 1200)
    turn(arm, fits, 6, arm.encoders.closed)
    found = fits.encoders()
    assert found.zeros[0] == pytest.approx(zero, abs=1)
    assert np.sign(fits.angles(found)[0]) == sign


def test_a_gripper_that_is_half_open(arm: ServoArm) -> None:
    fits = fitting(arm)
    fits.begin()
    turn(arm, fits, 6, arm.encoders.closed - 1200)
    turn(arm, fits, 6, arm.encoders.closed - 500)
    with pytest.raises(ValueError, match="isn't closed"):
        fits.encoders()


def test_numbering_new_servos(arm: ServoArm) -> None:
    """Out of the box, all of them are number 1."""
    boxed = {number: arm.servos[number] for number in range(1, 7)}
    for servo in boxed.values():
        servo.save(ID, b"\x01")
    fits = fitting(arm)
    for part in reversed(fits.parts):
        servo = boxed[part.servo.id]
        arm.servos.servos = {servo[ID, 1]: servo}  # only this one is connected
        fits.number(part)
        servo.restart()
        assert (servo[ID, 1], servo[LOCK, 1]) == (part.servo.id, 1)
    arm.servos.servos = boxed
    assert fits.missing() == []
    with pytest.raises(OSError, match="More than one servo"):
        fits.number(fits.parts[0])
    arm.servos.silent.update(range(1, 7))
    with pytest.raises(OSError, match="No servo answers"):
        fits.number(fits.parts[0])


def test_a_cable_that_comes_loose(arm: ServoArm) -> None:
    fits = fitting(arm)
    fits.begin()
    arm.servos.silent.add(6)
    assert [part.name for part in fits.missing()] == ["gripper"]
    with pytest.raises(OSError, match="gripper doesn't answer any more"):
        fits.look()
