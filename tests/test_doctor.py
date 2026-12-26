"""`ropaca doctor`, with a fake arm on a real serial port."""

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest
from typer.testing import CliRunner

from ropaca import doctor, own
from ropaca.cli import app
from servos import STATUS, TARGET, TORQUE, ServoArm


@pytest.fixture(autouse=True)
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("ROPACA_HOME", str(tmp_path))
    monkeypatch.delenv("ROPACA_ARM", raising=False)
    monkeypatch.setenv("NO_COLOR", "1")
    return tmp_path


def set_up(port: str, arm: ServoArm) -> None:
    own.save(own.Config(arm="so101", port=port))
    names = [joint.name for joint in arm.robot.profile.joints]
    own.save(
        own.Calibration(
            arm_model="so101",
            made=datetime(2026, 12, 27, 12, tzinfo=UTC),
            zeros=dict(zip(names, arm.encoders.zeros, strict=True)),
            gripper_closed=arm.encoders.closed,
            gripper_open=arm.encoders.open,
        )
    )


def test_a_computer_without_an_arm(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(doctor, "ports", lambda: {"/dev/ttyACM0": "USB Single Serial"})
    done = CliRunner().invoke(app, ["doctor"])
    assert done.exit_code == 0, done.output
    assert "none is set up, so skills run in simulation" in done.output
    assert "plugged in at /dev/ttyACM0. Run `ropaca setup`" in done.output


def test_an_arm_that_is_fine(plugged_in: tuple[str, ServoArm]) -> None:
    port, arm = plugged_in
    set_up(port, arm)
    done = CliRunner().invoke(app, ["doctor"])
    assert done.exit_code == 0, done.output
    assert f"SO-101, on {port}" in done.output
    assert "made on 27 December 2026" in done.output
    assert "all 6 answer, with 12.1 V and at most 31 °C" in done.output
    for servo in arm.servos.servos.values():  # it only looked
        assert (servo[TORQUE, 1], servo[TARGET, 2]) == (0, 0)


def test_an_arm_with_problems(plugged_in: tuple[str, ServoArm]) -> None:
    port, arm = plugged_in
    set_up(port, arm)
    arm.servos[2][STATUS, 1] = 0b100
    done = CliRunner().invoke(app, ["doctor"])
    assert done.exit_code == 4
    assert "the shoulder lift servo is too hot (31 °C)." in done.output
    arm.servos.silent.add(4)
    done = CliRunner().invoke(app, ["doctor", "--json"])
    assert done.exit_code == 4
    last = json.loads(done.stdout)[-1]
    assert last["name"] == "servos"
    assert not last["ok"]
    assert "The wrist flex servo (ID 4) doesn't answer" in last["text"]


def test_an_arm_that_is_not_plugged_in(home: Path) -> None:
    own.save(own.Config(arm="so101", port="/dev/nothing"))
    done = CliRunner().invoke(app, ["doctor"])
    assert "there is none, so nothing may move the arm. Run `ropaca setup`" in done.output
    (home / "config.yaml").write_text("schema_version: 1\narm: so102\nport: x\n")
    done = CliRunner().invoke(app, ["doctor"])
    assert done.exit_code == 4
    assert "Did you mean `so101`?" in done.output


def test_where_the_settings_come_from(home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def shown() -> dict[str, tuple[str, str]]:
        done = CliRunner().invoke(app, ["doctor", "--config", "--json"])
        return {each["name"]: (each["value"], each["from"]) for each in json.loads(done.stdout)}

    assert shown()["arm"] == ("so101", "the default")
    own.save(own.Config(arm="panda", port="/dev/ttyACM0", cameras={"front": 2}))
    file = str(home / "config.yaml")
    assert shown()["arm"] == ("panda", file)
    assert shown()["port"] == ("/dev/ttyACM0", file)
    assert shown()["front camera"] == ("2", file)
    monkeypatch.setenv("ROPACA_ARM", "wx250s")
    assert shown()["arm"] == ("wx250s", "ROPACA_ARM")
