import contextlib
import math
import os
import re
import shutil
import subprocess
import sys
import threading
from collections.abc import Callable, Iterator
from datetime import UTC, datetime
from pathlib import Path

import hypothesis
import pytest
import yaml

from boards import BoardArm
from ropaca import library, own
from ropaca.firmware import link
from ropaca.robot import Robot
from ropaca.serial_bus import bus
from servos import RealClock, ServoArm, SlowClock
from terminal import Terminal

# Typer looks for this when it is imported, and then writes in colour even if nobody is looking.
os.environ.pop("GITHUB_ACTIONS", None)

SKETCH = Path(__file__).parent / "arms/sketch/profile.yaml"

# How long an example takes depends on what else the computer is doing. It says nothing about
# whether the code is right.
hypothesis.settings.register_profile("ropaca", deadline=None)
hypothesis.settings.load_profile("ropaca")

# The sketch arm can work straight down as far as 28 cm, and pick-cube asks for 30.
SHORTER = ("radius_mm: [170, 300]", "radius_mm: [170, 250]")


def changed_skill(folder: Path, name: str, *changes: tuple[str, str], file: str) -> str:
    """The path of a copy of a built-in skill, with changes to one of its files."""
    if not (folder / name).exists():
        shutil.copytree(library.skill(name)[0], folder / name)
    path = folder / name / file
    text = path.read_text()
    for old, new in changes:
        assert text.count(old) == 1, old
        text = text.replace(old, new)
    path.write_text(text)
    return str(folder / name)


@pytest.fixture(scope="session")
def sketch() -> Robot:
    """A made-up arm, so that the tests don't depend on anyone's real one."""
    return Robot.load(SKETCH)


def set_up(port: str, arm: ServoArm) -> None:
    """What `ropaca setup` leaves behind."""
    own.save(own.Config(arm="so101", port=port))
    names = [joint.name for joint in arm.robot.profile.joints]
    own.save(
        own.Calibration(
            arm_model="so101",
            made=datetime(2026, 12, 27, 12, tzinfo=UTC),
            zeros=dict(zip(names, arm.encoders.zeros, strict=True)),
            gripper_closed=arm.encoders.closed,
            gripper_open=arm.encoders.open,
            ends_deg={joint.name: joint.limits_deg for joint in arm.robot.profile.joints},
        )
    )


@contextlib.contextmanager
def at_a_port(answer: Callable[[bytes], bytes]) -> Iterator[str]:
    """The name of a serial port, for something that answers to what it gets."""
    if sys.platform == "win32":
        pytest.skip("on Windows, only real devices have a serial port")
    import pty
    import tty

    ours, theirs = pty.openpty()
    tty.setraw(theirs)

    def listen() -> None:
        while not (data := os.read(ours, 1000)).endswith(b"end"):  # maybe right after the rest
            with contextlib.suppress(OSError):  # it was unplugged
                os.write(ours, answer(data))

    thread = threading.Thread(target=listen)
    thread.start()
    try:
        yield os.ttyname(theirs)
    finally:  # or a test that fails would leave the thread behind, and Python would never end
        os.write(theirs, b"end")
        thread.join()
        os.close(ours)
        os.close(theirs)


@pytest.fixture
def plugged_in(monkeypatch: pytest.MonkeyPatch) -> Iterator[tuple[str, ServoArm]]:
    """The name of a serial port with a fake SO-101 on it, and what happens at its end."""
    monkeypatch.setattr(bus, "BAUD", 115200)  # macOS refuses more for a port that isn't real
    monkeypatch.setattr(bus, "PATIENCE", 0.2)  # this fake arm shares a busy computer with others
    arm = ServoArm.of(library.arm("so101"), RealClock())

    def answer(data: bytes) -> bytes:
        arm.servos.write(data)
        arm.servos.clock.sleep(0.001)
        return arm.servos.read(1000)

    with at_a_port(answer) as port:
        yield port, arm


def others_can_read(file: Path) -> bool:
    if sys.platform != "win32":
        return file.stat().st_mode & 0o077 != 0
    # Python doesn't know the rights there. In this list, they stand after short names for groups:
    # everyone, whoever is signed in, users, whoever sits at the computer, and guests.
    ask = ["powershell", "-NoProfile", "-Command", f"(Get-Acl -LiteralPath '{file}').Sddl"]
    rights = subprocess.run(ask, capture_output=True, text=True, check=True).stdout
    assert "(A;" in rights
    return re.search(r"\(A;[^)]*;(WD|AU|BU|IU|BG)\)", rights) is not None


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A folder that belongs to this test alone, instead of the user's own."""
    monkeypatch.setenv("ROPACA_HOME", str(tmp_path))
    monkeypatch.delenv("ROPACA_ARM", raising=False)
    monkeypatch.setenv("NO_COLOR", "1")
    return tmp_path


@pytest.fixture
def arm(plugged_in: tuple[str, ServoArm]) -> ServoArm:
    """A fake SO-101 that is set up already."""
    set_up(*plugged_in)
    return plugged_in[1]


def calibration(arm: BoardArm) -> own.Calibration:
    joints, zeros = arm.robot.profile.joints, arm.pulses.zeros
    scales = [math.radians(scale) for scale in arm.pulses.per_radian]
    return own.Calibration(
        arm_model=arm.robot.profile.model,
        made=datetime(2026, 12, 27, 12, tzinfo=UTC),
        zeros={joint.name: round(zero) for joint, zero in zip(joints, zeros, strict=True)},
        us_per_deg={joint.name: scale for joint, scale in zip(joints, scales, strict=True)},
        gripper_closed=round(arm.pulses.closed),
        gripper_open=round(arm.pulses.open),
        ends_deg={joint.name: joint.limits_deg for joint in joints},
    )


@pytest.fixture
def homemade(tmp_path: Path, home: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[BoardArm]:
    """An SO-101 with hobby servos in it, that is set up already."""
    monkeypatch.setattr(link, "PATIENCE", 0.2)
    arm = BoardArm.like(library.arm("so101"), SlowClock())
    folder = tmp_path / "my-arm"
    shutil.copytree(arm.robot.file.parent, folder)
    (folder / "profile.yaml").write_text(yaml.safe_dump(arm.robot.profile.model_dump(mode="json")))

    def answer(data: bytes) -> bytes:
        arm.board.hear(data)
        return arm.board.say()

    with at_a_port(answer) as port:
        own.save(own.Config(arm=str(folder), port=port))
        own.save(calibration(arm))
        yield arm


@pytest.fixture
def start() -> Iterator[Callable[..., Terminal]]:
    if sys.platform == "win32":
        pytest.skip("Windows has no such terminals")
    started: list[Terminal] = []

    def start(*words: str, first: str = "") -> Terminal:
        started.append(Terminal(*words, first=first))
        return started[-1]

    yield start
    for each in started:
        each.program.kill()
        each.program.wait()
        each.close()


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    if sys.platform == "win32":
        skip = pytest.mark.skip(reason="ropaca moves no real arm on Windows")
        for item in items:
            if item.get_closest_marker("keeps_time"):
                item.add_marker(skip)
    if os.environ.get("CI") and sys.platform == "darwin":
        # GitHub's Macs stand still for a tenth of a second again and again, and no arm can be moved
        # from a computer like that. These tests run on its Linux machines, and before every push on
        # a Mac that isn't shared.
        skip = pytest.mark.skip(reason="this computer is too slow to keep time")
        for item in items:
            fake_arm = "plugged_in" in getattr(item, "fixturenames", ())
            if fake_arm or item.get_closest_marker("keeps_time"):
                item.add_marker(skip)
    if any(item.get_closest_marker("rendering") for item in items) and not _can_draw():
        skip = pytest.mark.skip(reason="this computer can't draw with OpenGL")
        for item in items:
            if item.get_closest_marker("rendering"):
                item.add_marker(skip)


def _can_draw() -> bool:
    if os.environ.get("CI") and sys.platform != "win32":  # see windows.yml
        # GitHub's Macs have no OpenGL. On its Linux machines these tests must run, so that a broken
        # setup shows up as a failure and not as a quiet skip.
        return sys.platform == "linux"
    import mujoco  # not at the top, because ropaca has to be first to choose how it draws

    try:
        mujoco.Renderer(mujoco.MjSpec().compile(), 16, 16).close()
    except Exception:  # each system has its own kind of error
        return False
    return True
