"""The arm on this computer. Two files describe it, and neither is ever shared.

The config says where it is plugged in, and the calibration how this one arm was put together. What
all arms of its type have in common is in its profile.
"""

import math
from collections.abc import Iterable
from pathlib import Path
from typing import Annotated, Literal, Self

import numpy as np
import yaml
from pydantic import AwareDatetime, Field, TypeAdapter, ValidationError, model_validator

from ropaca import APP_NAME, folders
from ropaca.firmware import FirmwareArm, Pulses
from ropaca.robot import Robot
from ropaca.ros2 import RosArm
from ropaca.schemas import FileError, files
from ropaca.schemas.base import Model, Pair, Positive, Range, Slug, Text, Triple, mistake
from ropaca.schemas.profile import Profile
from ropaca.serial_bus import Encoders, SerialBus
from ropaca.types import Array

HEAD = f"# Only about the arm on this computer. `{APP_NAME} setup` writes this file.\n"

# What a servo of this arm goes by: an encoder counts steps, and a hobby servo gets a pulse in
# microseconds. If the joint can't be at 0, the pulse for that is one that its servo never gets.
Reading = Annotated[int, Field(ge=-20_000, le=20_000)]
STEPS = range(4096)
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


class SheetPlace(Model):
    """Where the printed sheet lies on the table, in the arm's base frame: its middle."""

    position_mm: Pair
    turn_deg: Annotated[float, Field(description="Anticlockwise, seen from above.")]


class CameraPlace(Model):
    """How one camera sees, and where it stands in the arm's base frame."""

    made: AwareDatetime
    name: Annotated[str, Field(description="What the computer calls the camera.")] = ""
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
    sheet: Annotated[
        SheetPlace | None,
        Field(description="If the sheet stayed on the table, it shows whether the camera moves."),
    ] = None


class Calibration(Model):
    schema_version: Literal[1] = 1
    arm_model: Slug
    made: AwareDatetime
    zeros: Annotated[
        dict[str, Reading],
        Field(
            description="What each joint's encoder says where the model's joint is at 0. For a "
            "hobby servo, the pulse that turns it there, in microseconds. An arm in ROS has none "
            "of these numbers, because its own controllers know them."
        ),
    ] = {}  # noqa: RUF012 - Pydantic copies defaults
    us_per_deg: Annotated[
        dict[str, float],
        Field(
            description="Only for hobby servos: how much longer the pulse gets for each degree. "
            "Below 0 if a longer pulse turns the joint backwards."
        ),
    ] = {}  # noqa: RUF012 - Pydantic copies defaults
    gripper_closed: Reading = 0
    gripper_open: Reading = 0
    ends_deg: Annotated[
        dict[str, Range],
        Field(description="How far each joint of this one arm can turn."),
    ] = {}  # noqa: RUF012 - as above
    cameras: dict[Slug, CameraPlace] = {}  # noqa: RUF012 - as above

    @model_validator(mode="after")
    def _check(self) -> Self:
        encoders = [
            *((("zeros", name), steps) for name, steps in self.zeros.items()),
            (("gripper_closed",), self.gripper_closed),
            (("gripper_open",), self.gripper_open),
        ]
        for where, steps in encoders:
            if not self.us_per_deg and steps not in STEPS:
                raise mistake(
                    f"An encoder only counts from 0 to {STEPS[-1]}, and this is {steps}.",
                    f"Run `{APP_NAME} setup` for this arm.",
                    *where,
                )
        return self

    def shifted(self, zeros: Iterable[float], shift: Array) -> Self:
        """The same arm with better zero points, after its joints turned out to read this much less,
        in radians. It stops at the same places as before, but these have other names now."""
        ends = {
            name: (math.ceil(10 * (low + more)) / 10, math.floor(10 * (high + more)) / 10)
            for (name, (low, high)), more in zip(
                self.ends_deg.items(), np.degrees(shift).tolist(), strict=True
            )
        }
        return self.model_copy(
            update={"zeros": dict(zip(self.zeros, zeros, strict=True)), "ends_deg": ends}
        )

    def backend(self, robot: Robot, port: str) -> tuple[Robot, SerialBus | FirmwareArm | RosArm]:
        """This one arm, and what moves it. Raises FileError as `fit` does."""
        if robot.profile.controller.backend == "ros2":
            if self.arm_model != robot.profile.model:
                raise self._belongs_to_another(robot)
            return robot, RosArm(robot)
        robot, fits = self.fit(robot)
        if isinstance(fits, Encoders):
            return robot, SerialBus(robot, port, fits)
        try:
            return robot, FirmwareArm(robot, port, fits)
        except ValueError as error:
            raise self._does_not_fit(str(error)) from None

    def fit(self, robot: Robot) -> tuple[Robot, Encoders | Pulses]:
        """This one arm, which may turn a little less far than others of its type.

        Raises FileError if this belongs to another arm.
        """
        profile = robot.profile
        names = [joint.name for joint in profile.joints]
        guesses = profile.controller.guesses
        if (
            self.arm_model != profile.model
            or not (set(names) == set(self.zeros) == set(self.ends_deg))
            or set(self.us_per_deg) != (set(names) if guesses else set())
        ):
            raise self._belongs_to_another(robot)
        data = profile.model_dump()
        for joint in data["joints"]:
            low, high = joint["limits_deg"]
            least, most = self.ends_deg[joint["name"]]
            joint["limits_deg"] = max(low, least), min(high, most)
        try:
            fitted = Robot(Profile.model_validate(data), robot.file)
        except ValidationError:
            raise self._does_not_fit(
                "With these ends, the arm can't get to its home pose."
            ) from None
        zeros = [self.zeros[name] for name in names]
        if guesses:
            per_radian = [math.degrees(self.us_per_deg[name]) for name in names]
            return fitted, Pulses(zeros, per_radian, self.gripper_closed, self.gripper_open)
        return fitted, Encoders(zeros, self.gripper_closed, self.gripper_open)

    def _belongs_to_another(self, robot: Robot) -> FileError:
        name = robot.profile.display_name
        return self._does_not_fit(f"This is the calibration of another arm, and yours is a {name}.")

    def _does_not_fit(self, why: str) -> FileError:
        fix = f"Run `{APP_NAME} setup` for this arm."
        return files.mistake_at(calibration_file(), ("arm_model",), why, fix)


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
