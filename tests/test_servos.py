"""The fake servos answer as in the maker's own examples, and fail as they are told to.

The messages are copied from https://docs.waveshare.com/Servo_Communication_Protocol
"""

import pytest

from servos import LOCK, OFFSET, PLACE, TARGET, TORQUE, Servos


def ask(servos: Servos, message: str) -> str:
    servos.write(bytes.fromhex(message))
    servos.clock.sleep(0.01)
    return servos.read(1000).hex(" ").upper()


@pytest.fixture
def servos() -> Servos:
    return Servos(range(1, 5))


def test_the_examples_in_the_documents(servos: Servos) -> None:
    assert ask(servos, "FF FF 01 02 01 FB") == "FF FF 01 02 00 FC"  # is number 1 there?

    servos[1].place = 0x0518
    servos.clock.sleep(0.01)
    servos.pass_time()
    assert ask(servos, "FF FF 01 04 02 38 02 BE") == "FF FF 01 04 00 18 05 DD"  # where is it?

    # Number 1 goes to 2048 at a speed of 1000.
    assert ask(servos, "FF FF 01 09 03 2A 00 08 00 00 E8 03 D5") == "FF FF 01 02 00 FC"
    assert servos[1].registers[42:48].hex(" ") == "00 08 00 00 e8 03"

    # The same for all four at once. Nobody answers to that.
    everyone = (
        "FF FF FE 20 83 2A 06 01 00 08 00 00 E8 03 02 00 08 00 00 E8 03 "
        "03 00 08 00 00 E8 03 04 00 08 00 00 E8 03 58"
    )
    assert ask(servos, everyone) == ""
    assert all(servos[i].registers[42:48].hex(" ") == "00 08 00 00 e8 03" for i in range(1, 5))

    # Where numbers 1 and 2 are, how fast, and so on. The documents only show what this looks like.
    first, second = ask(servos, "FF FF FE 06 82 38 08 01 02 36").split("FF FF ")[1:]
    assert first.startswith("01 0A 00 18 05")
    assert second.startswith("02 0A 00 00 08")


def test_a_wrong_checksum_is_ignored(servos: Servos) -> None:
    assert ask(servos, "FF FF 01 02 01 FA") == ""


def test_a_target_from_before(servos: Servos) -> None:
    """What makes a careless program dangerous: a new servo's target is 0, and it goes there."""
    servos[1].write(TORQUE, b"\x01")
    servos.clock.sleep(3)
    servos.pass_time()
    assert servos[1][PLACE, 2] < 5


def test_what_survives_without_power(servos: Servos) -> None:
    servo = servos[1]
    servo.write(OFFSET, b"\x05")
    servo.write(TARGET, b"\x05")
    servo.restart()
    assert (servo[OFFSET, 2], servo[TARGET, 2]) == (0, 0)
    servo.write(LOCK, b"\x00")
    servo.write(OFFSET, b"\x05")
    servo.restart()
    assert servo[OFFSET, 2] == 5
