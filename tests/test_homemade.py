"""Homemade arms from beginning to end: a program in its own terminal, and the simulated board of an
arm with hobby servos on a serial port."""

import math
import shutil
import subprocess
import sys
from collections.abc import Callable, Iterator
from datetime import UTC, datetime
from pathlib import Path

import pytest
import yaml
from typer.testing import CliRunner

from boards import BoardArm
from conftest import at_a_port
from ropaca import library, own, recorder
from ropaca.cli import app
from ropaca.firmware import FirmwareArm, link
from ropaca.robot import Robot
from ropaca.schemas import FileError
from servos import RealClock
from terminal import PROGRAM, Terminal

pytestmark = pytest.mark.usefixtures("home")

PARTS = ["shoulder pan", "shoulder lift", "elbow flex", "wrist flex", "wrist roll", "gripper"]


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
    arm = BoardArm.like(library.arm("so101"), RealClock())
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


def on(arm: BoardArm) -> list[bool]:
    """Which servos get a pulse."""
    return [arm.board.pulse(output) > 0 for output in range(6)]


def test_a_run_from_beginning_to_end(homemade: BoardArm, start: Callable[..., Terminal]) -> None:
    program = start("run", "wave", "--times", "1")
    program.until('Type "go"')
    assert "Its servos can't say where they are" in program.shown
    assert "at most 25% of what the arm may do" in program.shown
    assert not any(on(homemade))
    program.type("go\n")
    for i, part in enumerate(PARTS):
        program.until(f"The {part} comes next. It can jump.")
        assert on(homemade) == [True] * i + [False] * (6 - i)
    program.until("The arm holds itself now.")
    assert program.ends(60) == 0, program.shown
    assert all(on(homemade))

    run = recorder.load(1)
    assert run.estimated
    assert not run.simulated
    listed = subprocess.run(
        [sys.executable, "-c", PROGRAM, "logs"], capture_output=True, text=True
    ).stdout
    assert "a real SO-101, positions estimated" in listed

    # It still holds its position, so nothing can jump when the next program takes over.
    again = start("control")
    again.until('Type "go"')
    again.type("go\n")
    again.until("Now the keys work.")
    assert "comes next" not in again.shown
    again.until("(estimated)")
    again.type("q")
    assert again.ends() == 0

    freed = subprocess.run(
        [sys.executable, "-c", PROGRAM, "stop", "--release", "--yes"],
        capture_output=True,
        text=True,
        stdin=subprocess.DEVNULL,
    )
    assert freed.returncode == 0, freed.stderr
    assert not any(on(homemade))


def test_a_stop_while_the_servos_are_switched_on(
    homemade: BoardArm, start: Callable[..., Terminal]
) -> None:
    program = start("run", "wave")
    program.until('Type "go"')
    program.type("go\n")
    program.until("The elbow flex comes next.")
    program.type(" ")
    assert program.ends() == 130, program.shown
    assert on(homemade) == [True, True, False, False, False, False]
    assert "wrist flex comes next" not in program.shown


def test_the_doctor(homemade: BoardArm) -> None:
    done = CliRunner().invoke(app, ["doctor"])
    assert done.exit_code == 0, done.output
    assert ", with firmware 0.4.0. Whether its 6 servos work, nobody can tell" in done.output
    assert not any(on(homemade))


def test_its_calibration(sketch: Robot) -> None:
    arm = BoardArm.like(sketch)
    ours = calibration(arm)
    robot, backend = ours.backend(arm.robot, "/dev/none")
    assert isinstance(backend, FirmwareArm)
    assert robot.limits == pytest.approx(arm.robot.limits)
    own.save(ours)
    assert own.calibration() == ours

    with pytest.raises(FileError, match="calibration of another arm"):
        ours.fit(sketch)  # which has other servos
    without = ours.model_copy(update={"us_per_deg": {}})
    with pytest.raises(FileError, match="calibration of another arm"):
        without.fit(arm.robot)
    twice = {name: 2 * scale for name, scale in ours.us_per_deg.items()}
    with pytest.raises(FileError, match=r"its servo takes(.|\n)*ropaca setup"):
        ours.model_copy(update={"us_per_deg": twice}).backend(arm.robot, "/dev/none")
