"""`ropaca doctor`, with a fake arm on a real serial port."""

import json
import sys
from pathlib import Path

import pytest
from typer.testing import CliRunner

from conftest import set_up
from ropaca import cameras, doctor, own
from ropaca.cli import app
from servos import STATUS, TARGET, TORQUE, ServoArm

pytestmark = pytest.mark.usefixtures("home")


def test_a_computer_without_an_arm(monkeypatch: pytest.MonkeyPatch) -> None:
    if sys.platform == "win32":
        pytest.skip("ropaca moves no real arm on Windows")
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


def test_its_cameras(plugged_in: tuple[str, ServoArm], monkeypatch: pytest.MonkeyPatch) -> None:
    set_up(*plugged_in)
    config, calibration = own.config(), own.calibration()
    assert config
    assert calibration
    place = own.CameraPlace(
        made=calibration.made,
        name="C270",
        width=640,
        height=480,
        focal_px=(600, 600),
        centre_px=(320, 240),
        distortion=[],
        position_mm=(500, 0, 500),
        rotation=(1, 0, 0, 0),
        error_mm=2.9,
    )
    own.save(config.model_copy(update={"cameras": {"front": 0}}))
    own.save(calibration.model_copy(update={"cameras": {"front": place}}))
    for there, code, text in (
        ({0: "C270"}, 0, "C270, calibrated on 27 December 2026. It was 3 mm off."),
        ({0: "FaceTime", 1: "C270"}, 0, "C270, calibrated on"),  # it got another number
        ({0: "FaceTime"}, 4, "This computer has no cameras called C270. Is it plugged in?"),
        ({1: "C270", 2: "C270"}, 4, "This computer has 2 cameras called C270. Nobody can tell"),
    ):
        monkeypatch.setattr(cameras, "found", lambda there=there: there)
        done = CliRunner().invoke(app, ["doctor"])
        assert (done.exit_code, text in " ".join(done.output.split())) == (code, True), done.output


def test_an_arm_that_is_not_plugged_in(home: Path) -> None:
    if sys.platform == "win32":
        pytest.skip("ropaca moves no real arm on Windows")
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
