"""The two files about the arm on this computer."""

from datetime import UTC, datetime
from pathlib import Path

import pytest

from ropaca import own
from ropaca.robot import Robot
from ropaca.schemas import FileError

NOW = datetime(2026, 12, 27, 10, 0, tzinfo=UTC)
CONFIG = own.Config(arm="so101", port="/dev/ttyACM0", cameras={"front": 1})
CAMERA = own.CameraPlace(
    made=NOW,
    width=640,
    height=480,
    focal_px=(600.5, 601),
    centre_px=(320, 240),
    distortion=[0.1, -0.2],
    position_mm=(400, 0, 350),
    rotation=(0, 1, 0, 0),
    error_mm=2.5,
)


@pytest.fixture(autouse=True)
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("ROPACA_HOME", str(tmp_path))
    return tmp_path


def calibration(robot: Robot) -> own.Calibration:
    return own.Calibration(
        arm_model=robot.profile.model,
        made=NOW,
        zeros={joint.name: 100 * i for i, joint in enumerate(robot.profile.joints)},
        gripper_closed=2000,
        gripper_open=3000,
        cameras={"front": CAMERA},
    )


def test_nothing_is_set_up_at_first() -> None:
    assert own.config() is None
    assert own.calibration() is None


def test_what_is_saved_comes_back(sketch: Robot) -> None:
    own.save(CONFIG)
    own.save(calibration(sketch))
    assert own.config() == CONFIG
    saved = own.calibration()
    assert saved == calibration(sketch)
    encoders = saved.encoders(sketch.profile)
    assert (list(encoders.zeros), encoders.closed, encoders.open) == (
        [0, 100, 200, 300, 400],
        2000,
        3000,
    )


def test_the_calibration_of_another_arm(sketch: Robot) -> None:
    other = calibration(sketch).model_copy(update={"arm_model": "so101"})
    own.save(other)
    with pytest.raises(FileError, match=r"another arm, and yours is a Sketch test arm(.|\n)*setup"):
        other.encoders(sketch.profile)


@pytest.mark.parametrize("damage", [("waist: 0", "waist: 5000"), ("waist: 0", "waist: x")])
def test_a_damaged_calibration_is_never_used(
    sketch: Robot, home: Path, damage: tuple[str, str]
) -> None:
    own.save(calibration(sketch))
    file = home / "calibration.yaml"
    file.write_text(file.read_text().replace(*damage))
    with pytest.raises(FileError, match="waist"):
        own.calibration()


def test_a_calibration_without_one_of_the_joints(sketch: Robot, home: Path) -> None:
    own.save(calibration(sketch))
    file = home / "calibration.yaml"
    file.write_text(file.read_text().replace("  waist: 0\n", ""))
    saved = own.calibration()
    assert saved
    with pytest.raises(FileError, match="another arm"):
        saved.encoders(sketch.profile)
