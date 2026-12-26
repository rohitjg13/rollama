"""The arm on this computer. Two files describe it, and neither is ever shared.

The config says where it is plugged in, and the calibration how this one arm was put together. What
all arms of its type have in common is in its profile.
"""

from pathlib import Path
from typing import Annotated, Literal

import yaml
from pydantic import AwareDatetime, Field, TypeAdapter

from ropaca import APP_NAME, folders
from ropaca.schemas import files
from ropaca.schemas.base import Model, Pair, Positive, Slug, Text, Triple
from ropaca.schemas.profile import Profile
from ropaca.serial_bus import Encoders

HEAD = f"# Only about the arm on this computer. `{APP_NAME} setup` writes this file.\n"

Steps = Annotated[int, Field(ge=0, le=4095)]
Pixels = Annotated[int, Field(ge=1, le=10_000)]
Quaternion = Annotated[tuple[float, float, float, float], Field(strict=False)]


class Config(Model):
    schema_version: Literal[1] = 1
    arm: Annotated[Text, Field(description="The profile's name, or its folder.")]
    port: Annotated[Text, Field(examples=["/dev/ttyACM0"])]
    cameras: Annotated[
        dict[Slug, Annotated[int, Field(ge=0)]],
        Field(description="Which of the computer's cameras has which role."),
    ] = {}  # noqa: RUF012 - Pydantic copies defaults


class CameraPlace(Model):
    """How one camera sees, and where it stands in the arm's base frame."""

    made: AwareDatetime
    width: Pixels
    height: Pixels
    focal_px: Pair
    centre_px: Pair
    distortion: Annotated[list[float], Field(max_length=5, description="k1, k2, p1, p2 and k3")]
    position_mm: Triple
    rotation: Annotated[
        Quaternion, Field(description="w, x, y, z, from the camera's frame to the base frame")
    ]
    error_mm: Annotated[Positive, Field(description="How far off the final check was.")]


class Calibration(Model):
    schema_version: Literal[1] = 1
    arm_model: Slug
    made: AwareDatetime
    zeros: Annotated[
        dict[str, Steps],
        Field(description="What each joint's encoder says where the model's joint is at 0."),
    ]
    gripper_closed: Steps
    gripper_open: Steps
    cameras: dict[Slug, CameraPlace] = {}  # noqa: RUF012 - as above

    def encoders(self, profile: Profile) -> Encoders:
        """Raises FileError if this belongs to another arm."""
        names = [joint.name for joint in profile.joints]
        if self.arm_model != profile.model or set(names) != set(self.zeros):
            raise files.mistake_at(
                calibration_file(),
                ("arm_model",),
                f"This is the calibration of another arm, and yours is a {profile.display_name}.",
                f"Run `{APP_NAME} setup` for this one.",
            )
        return Encoders(
            [self.zeros[name] for name in names], self.gripper_closed, self.gripper_open
        )


CONFIG, CALIBRATION = TypeAdapter(Config), TypeAdapter(Calibration)


def config_file() -> Path:
    return folders.data() / "config.yaml"


def calibration_file() -> Path:
    return folders.data() / "calibration.yaml"


def config() -> Config | None:
    """None if no real arm is set up. Raises FileError."""
    return files.read(config_file(), CONFIG) if config_file().exists() else None


def calibration() -> Calibration | None:
    """None if there is none yet. Raises FileError."""
    return files.read(calibration_file(), CALIBRATION) if calibration_file().exists() else None


def save(what: Config | Calibration) -> None:
    file = config_file() if isinstance(what, Config) else calibration_file()
    folders.write(file, HEAD + yaml.dump(what.model_dump(), Dumper=_InFull, sort_keys=False))


class _InFull(yaml.SafeDumper):
    """Without aliases for values that appear twice, because `files.read` doesn't allow any."""

    def ignore_aliases(self, data: object) -> bool:
        return True
