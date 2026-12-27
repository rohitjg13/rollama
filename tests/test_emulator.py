"""The firmware that ropaca ships, in an emulated ESP32. Without the emulator, these are skipped.

It is Espressif's version of QEMU: https://github.com/espressif/qemu/releases. Say where it is with
ROPACA_EMULATOR. It has no servos and no PCA9685, and it isn't a real board.
"""

import os
import socket
import subprocess
import threading
import time
from collections.abc import Iterator
from pathlib import Path

import numpy as np
import pytest

from boards import BoardArm
from ropaca import firmware
from ropaca.cli.flashing import IMAGE
from ropaca.firmware import FirmwareArm, Link, messages
from ropaca.firmware import link as cables
from ropaca.firmware.messages import GO_ON, Kind, Output, Phase, Status, Why
from ropaca.kinematics import Kinematics
from ropaca.kinematics.motion import plan
from ropaca.robot import Robot
from ropaca.runtime import controller
from ropaca.runtime.controller import Controller
from ropaca.safety import SafetyLayer
from ropaca.schemas import Profile

EMULATOR = os.environ.get("ROPACA_EMULATOR", "")

pytestmark = pytest.mark.skipif(not EMULATOR, reason="ROPACA_EMULATOR isn't set")


class Socket:
    """The emulated board's USB cable, as a `serial.Serial`."""

    def __init__(self, port: int) -> None:
        self._socket = socket.create_connection(("127.0.0.1", port), timeout=5)
        self._socket.settimeout(0.002)

    def write(self, data: bytes, /) -> int:
        self._socket.sendall(data)
        return len(data)

    def read(self, size: int = 1, /) -> bytes:
        try:
            return self._socket.recv(size)
        except TimeoutError:
            return b""

    def reset_input_buffer(self) -> None: ...

    def close(self) -> None:
        self._socket.close()


@pytest.fixture
def cable(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Socket]:
    # An emulated chip can be slower than a real one, and then the control loop is late as well.
    monkeypatch.setattr(cables, "PATIENCE", 0.2)
    monkeypatch.setattr(controller, "LATEST", 2)
    flash = tmp_path / "flash.bin"
    flash.write_bytes(IMAGE.read_bytes().ljust(4 * 2**20, b"\xff"))
    with socket.socket() as free:
        free.bind(("127.0.0.1", 0))
        port = free.getsockname()[1]
    options = ["-nographic", "-machine", "esp32", "-monitor", "none", "-no-reboot"]
    drive = ["-drive", f"file={flash},if=mtd,format=raw"]
    serial = ["-serial", f"tcp:127.0.0.1:{port},server=on,wait=on"]
    emulator = subprocess.Popen([EMULATOR, *options, *drive, *serial], stdin=subprocess.DEVNULL)
    try:
        for _ in range(100):
            try:
                cable = Socket(port)
                break
            except OSError:
                time.sleep(0.1)
        yield cable
        cable.close()
    finally:
        emulator.kill()
        emulator.wait()


def test_the_shipped_firmware_starts_and_keeps_its_promises(cable: Socket) -> None:
    link = Link("emulated", open_port=lambda name: cable)
    assert link.meet().firmware == firmware.SHIPPED

    outputs = [Output(False, 13, 500, 2500, 1000), Output(False, 33, 1000, 2000, 1000)]
    assert Status.read(link.ask(Kind.CONFIGURE, messages.configure(outputs))).on == (False, False)
    for output in (0, 1):
        link.ask(Kind.ENABLE, messages.enable(output, 1500))

    # A pulse changes as fast as it may, and no faster.
    start = time.monotonic()
    link.ask(Kind.SET_TARGETS, messages.targets([2500, 1500]))
    while time.monotonic() - start < 0.4:
        first, second = Status.read(link.ask(Kind.GET_STATE)).pulses
        assert first - 1500 < 1000 * (time.monotonic() - start) + 40
        assert second == 1500
    assert first > 1700

    # Silence stops it.
    time.sleep(0.4)
    state = Status.read(link.ask(Kind.GET_STATE))
    assert (state.phase, state.why) == (Phase.STOPPED, Why.LOST)
    assert first < state.pulses[0] < first + 330
    with pytest.raises(ValueError, match="it has stopped"):
        link.ask(Kind.SET_TARGETS, messages.targets([2500, 1500]))
    link.ask(Kind.ENABLE, messages.enable(GO_ON))

    # There is no servo board.
    link.ask(Kind.STOP, b"\1")
    with pytest.raises(ValueError, match="PCA9685"):
        link.ask(Kind.CONFIGURE, messages.configure([Output(True, 0, 500, 2500, 1000)]))


def test_an_arm_moves_through_the_safety_layer(cable: Socket, sketch: Robot) -> None:
    """Everything between a posture and the chip's outputs, in real time."""
    arm = BoardArm.like(sketch)
    data = arm.robot.profile.model_dump()
    data["gripper"]["actuator"] |= {"pin": 32, "channel": None}
    robot = Robot(Profile.model_validate(data), sketch.file)
    backend = FirmwareArm(robot, "emulated", arm.pulses, open_port=lambda name: cable)
    layer = SafetyLayer(backend, robot)
    layer.connect()
    layer.enable()
    there = robot.home + np.radians([20, 5, -10, -10, 30])
    motion = plan(Kinematics(robot), [robot.home, there], speed=0.5)
    with Controller(
        layer, live=True, limit=20, stop=threading.Event(), on_tick=lambda state, sent: None
    ) as controller:
        controller.follow(motion)
        controller.wait(1)  # in which it says that it goes on holding the position
    layer.stop()
    state = layer.read()
    assert state.estimated
    assert state.joints == pytest.approx(there, abs=0.005)
    layer.disconnect()
