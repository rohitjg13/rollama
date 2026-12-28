"""A robot profile describes one type of arm. It never mentions tasks."""

import math
from collections import Counter
from pathlib import Path
from typing import Annotated, Literal, Self

from pydantic import Field, TypeAdapter, model_validator

from ropaca.schemas import files
from ropaca.schemas.base import (
    Model,
    Positive,
    Range,
    RelativePath,
    Slug,
    Text,
    Triple,
    Version,
    major,
    metres,
    mistake,
    radians,
)

Feedback = Literal["none", "position", "position_and_load"]
FEEDBACK_ORDER: tuple[Feedback, ...] = ("none", "position", "position_and_load")

# How long an arm takes to reach full speed when the profile doesn't say. Slow enough to be gentle.
SECONDS_TO_FULL_SPEED = 0.25


class PwmServo(Model):
    """A hobby servo on a pin of the board, or on a channel of a PCA9685 servo board."""

    type: Annotated[Literal["pwm_servo"], Field(description="The kind of servo.")]
    pin: Annotated[
        int | None,
        Field(
            ge=0,
            le=48,
            description="Its pin, if it is wired to the board itself. Give this or `channel`.",
            examples=[13],
        ),
    ] = None
    channel: Annotated[
        int | None,
        Field(ge=0, le=15, description="Its channel, if it is on a PCA9685.", examples=[0]),
    ] = None
    pulse_us: Annotated[
        Range,
        Field(
            description="The shortest and the longest pulse that it takes, in microseconds.",
            examples=[[500, 2500]],
        ),
    ] = (500, 2500)
    travel_deg: Annotated[
        Positive, Field(description="How far it turns from one to the other.", examples=[180])
    ] = 180

    @model_validator(mode="after")
    def _check(self) -> Self:
        if (self.pin is None) == (self.channel is None):
            raise mistake(
                "A PWM servo needs either a pin or a channel, not both.",
                "Give `pin` if it is wired to the board, or `channel` if it is on a PCA9685.",
            )
        if self.pulse_us[0] < 400 or self.pulse_us[1] > 2700:
            raise mistake(
                "These pulse lengths are outside what hobby servos accept (400 to 2700).",
                "Most use [500, 2500] or [1000, 2000]. Check the servo's datasheet.",
                "pulse_us",
            )
        return self


class BusServo(Model):
    """A smart servo with an ID, sharing one cable with the others."""

    type: Annotated[Literal["bus_servo"], Field(description="The kind of servo.")]
    id: Annotated[
        int, Field(ge=1, le=253, description="Its number on the shared cable.", examples=[1])
    ]
    model: Annotated[
        Literal["sts3215"],
        Field(description="So far there is only this one.", examples=["sts3215"]),
    ]
    max_torque_percent: Annotated[
        int,
        Field(
            ge=1,
            le=100,
            description="How much of its strength the servo may use.",
            examples=[50],
        ),
    ] = 100


Actuator = Annotated[PwmServo | BusServo, Field(discriminator="type")]
SERVO = Field(description="Its servo, if the backend is `serial_bus` or `firmware`.")
TELLS = Field(description="What its motor can report.")


class Offset(Model):
    """A fixed move and turn. The turn is roll, pitch, yaw about the fixed x, y and z axes."""

    xyz_mm: Annotated[
        Triple, Field(description="How far to move, along x, y and z.", examples=[[-30, 0, -10]])
    ] = (0, 0, 0)
    rpy_deg: Annotated[
        Triple, Field(description="Roll, pitch and yaw, in this order.", examples=[[0, 0, -90]])
    ] = (0, 0, 0)

    @property
    def xyz(self) -> tuple[float, float, float]:
        return metres(self.xyz_mm)

    @property
    def rpy(self) -> tuple[float, float, float]:
        roll, pitch, yaw = self.rpy_deg
        return math.radians(roll), math.radians(pitch), math.radians(yaw)


class Geometry(Model):
    """The arm's shape, from a URDF or MJCF file."""

    file: Annotated[
        RelativePath,
        Field(description="The model, in the profile's folder.", examples=["my_arm.urdf"]),
    ]
    tool_link: Annotated[
        Text,
        Field(description="The link, body or site at the gripper's tip.", examples=["gripper_tip"]),
    ]
    base_offset: Annotated[
        Offset,
        Field(description="From the base frame, on the table, to the origin of the model."),
    ] = Offset()
    tool_offset: Annotated[
        Offset, Field(description="From `tool_link` to the tool frame, between the fingertips.")
    ] = Offset()


class Joint(Model):
    name: Annotated[
        Text, Field(description="The joint's name in the geometry file.", examples=["base"])
    ]
    actuator: Annotated[Actuator | None, SERVO] = None
    limits_deg: Annotated[
        Range, Field(description="From and to where it may turn.", examples=[[-90, 90]])
    ]
    home_deg: Annotated[
        float,
        Field(description="Where it rests. Every run begins there.", examples=[0]),
    ] = 0
    reversed: Annotated[
        bool, Field(description="True if the servo turns the opposite way to the model.")
    ] = False
    max_speed_dps: Annotated[
        Positive,
        Field(le=720, description="How many degrees it may turn in a second.", examples=[60]),
    ]
    max_accel_dps2: Annotated[
        Positive | None,
        Field(
            description="How much faster it may get within a second. If you leave this out, it "
            "takes a quarter of a second to its full speed.",
            examples=[240],
        ),
    ] = None
    feedback: Annotated[Feedback, TELLS] = "none"
    zero_by_eye: Annotated[
        Text | None,
        Field(
            description="For a joint without ends to feel for: how it looks at 0, as something to "
            "do by hand.",
            examples=["Turn the hand until one finger is straight above the other."],
        ),
    ] = None

    @property
    def limits(self) -> tuple[float, float]:
        return radians(self.limits_deg)

    @property
    def home(self) -> float:
        return math.radians(self.home_deg)

    @property
    def max_speed(self) -> float:
        return math.radians(self.max_speed_dps)

    @property
    def max_accel(self) -> float:
        if self.max_accel_dps2 is not None:
            return math.radians(self.max_accel_dps2)
        return self.max_speed / SECONDS_TO_FULL_SPEED

    @model_validator(mode="after")
    def _check(self) -> Self:
        low, high = self.limits_deg
        if not low <= self.home_deg <= high:
            raise mistake(
                f"Home ({self.home_deg:g}) is outside this joint's limits ({low:g} to {high:g}).",
                "Choose a home position the joint can reach.",
                "home_deg",
            )
        if isinstance(self.actuator, PwmServo) and high - low > self.actuator.travel_deg:
            raise mistake(
                f"These limits cover {high - low:g} degrees, but the servo only turns "
                f"{self.actuator.travel_deg:g}.",
                "Make the limits narrower, or correct `travel_deg`.",
                "limits_deg",
            )
        return self


class Gripper(Model):
    """Two fingers. What a skill sees is a number from 0 (closed) to 1 (open)."""

    type: Annotated[
        Literal["parallel", "pivot"],
        Field(
            description="`parallel`: both fingers slide together. `pivot`: one finger is fixed and "
            "the other swings towards it, from the tool's +y side."
        ),
    ]
    joint: Annotated[
        Text,
        Field(
            description="The joint in the geometry file that moves the fingers.",
            examples=["finger"],
        ),
    ]
    actuator: Annotated[Actuator | None, SERVO] = None
    open_deg: Annotated[
        float | None,
        Field(description="Where that joint is when the gripper is wide open.", examples=[60]),
    ] = None
    closed_deg: Annotated[
        float | None, Field(description="Where it is when the fingers touch.", examples=[5])
    ] = None
    open_mm: Annotated[
        float | None,
        Field(description="The same for a joint that slides instead of turning.", examples=[30]),
    ] = None
    closed_mm: Annotated[
        float | None,
        Field(description="The same for a joint that slides instead of turning.", examples=[0]),
    ] = None
    max_opening_mm: Annotated[
        Positive,
        Field(description="How far apart the fingers are when it is wide open.", examples=[55]),
    ]
    seconds_to_close: Annotated[
        Positive, Field(le=10, description="How long it takes to close.", examples=[0.8])
    ] = 0.8
    feedback: Annotated[Feedback, TELLS] = "none"

    @property
    def max_opening(self) -> float:
        return self.max_opening_mm / 1000

    @model_validator(mode="after")
    def _check(self) -> Self:
        for unit in ("deg", "mm"):
            open_, closed = getattr(self, f"open_{unit}"), getattr(self, f"closed_{unit}")
            if (open_ is None) != (closed is None):
                there, gone = ("open", "closed") if closed is None else ("closed", "open")
                raise mistake(
                    f"There is `{there}_{unit}` but no `{gone}_{unit}`.",
                    f"Add `{gone}_{unit}`.",
                    f"{there}_{unit}",
                )
            if open_ is not None and open_ == closed:
                raise mistake(
                    "Open and closed are the same, so the gripper would never move.",
                    "Measure both positions.",
                    f"open_{unit}",
                )
        if self.open_deg is None and self.open_mm is None:
            raise mistake(
                "The gripper's open and closed positions are missing.",
                "Add `open_deg` and `closed_deg`, or `open_mm` and `closed_mm` if it slides.",
            )
        if isinstance(self.actuator, PwmServo) and self.open_deg is None:
            raise mistake(
                "The servo's open and closed angles are missing.",
                "Add `open_deg` and `closed_deg`. Keep `open_mm` and `closed_mm` for the model.",
            )
        return self


class Camera(Model):
    role: Annotated[
        Slug,
        Field(
            description="What it is for. A skill asks for a camera with this word.",
            examples=["front"],
        ),
    ]
    mount: Annotated[
        Literal["fixed", "wrist"],
        Field(description="`fixed` stands beside the arm. `wrist` moves with the gripper."),
    ]
    min_width: Annotated[
        int,
        Field(
            ge=160, le=4096, description="How many pixels wide its pictures are.", examples=[640]
        ),
    ] = 640
    min_height: Annotated[
        int, Field(ge=120, le=4096, description="How many pixels high they are.", examples=[480])
    ] = 480


class Workspace(Model):
    """A box, in the base frame, that the tool never leaves."""

    min: Annotated[Triple, Field(description="The lowest x, y and z.", examples=[[50, -250, 0]])]
    max: Annotated[Triple, Field(description="The highest x, y and z.", examples=[[280, 250, 300]])]

    @model_validator(mode="after")
    def _check(self) -> Self:
        for axis, low, high in zip("xyz", self.min, self.max, strict=True):
            if low >= high:
                raise mistake(
                    f"In {axis}, `min` ({low:g}) isn't below `max` ({high:g}).",
                    "`min` is the low corner of the box, and `max` is the high corner.",
                )
        return self


class Limits(Model):
    payload_g: Annotated[float, Field(ge=0, description="How much it can carry.", examples=[100])]
    payload_source: Annotated[
        Literal["estimated", "measured", "manufacturer"],
        Field(description="Where the payload number comes from. Users always see this."),
    ]
    max_tool_speed_mps: Annotated[
        Positive,
        Field(le=1, description="How many metres the hand may move in a second.", examples=[0.25]),
    ]
    workspace_mm: Annotated[Workspace, Field(description="Where the hand may be.")]

    @property
    def payload(self) -> float:
        return self.payload_g / 1000

    @property
    def workspace(self) -> tuple[tuple[float, float, float], tuple[float, float, float]]:
        return metres(self.workspace_mm.min), metres(self.workspace_mm.max)


class Controller(Model):
    backend: Annotated[
        Literal["sim", "serial_bus", "firmware", "ros2"],
        Field(
            description="`sim`: only exists in simulation. `serial_bus`: smart servos. `firmware`: "
            "hobby servos on a board with our firmware. `ros2`: an arm that runs in ROS 2."
        ),
    ]
    board: Annotated[
        Literal["esp32"] | None,
        Field(description="For `firmware`. So far there is only this one.", examples=["esp32"]),
    ] = None
    arm_controller: Annotated[
        Text | None,
        Field(description="For `ros2`: what moves the joints.", examples=["arm_controller"]),
    ] = None
    gripper_controller: Annotated[
        Text | None,
        Field(description="For `ros2`: what moves the gripper.", examples=["gripper_controller"]),
    ] = None

    @property
    def guesses(self) -> bool:
        """Whether the arm can't tell where it is, because hobby servos never do."""
        return self.backend == "firmware"


class Profile(Model):
    """One type of robot arm."""

    schema_version: Annotated[
        Literal[1], Field(description="Of this format. So far there is only 1.", examples=[1])
    ]
    model: Annotated[
        Slug,
        Field(
            description="What commands call it. Lower-case letters, digits and single hyphens.",
            examples=["my-arm"],
        ),
    ]
    profile_version: Annotated[
        Version,
        Field(
            description="Three numbers, such as 1.0.0. Results of tests only count for profiles "
            "with the same first number.",
            examples=["1.0.0"],
        ),
    ]
    display_name: Annotated[
        Text, Field(description="What people see.", examples=["My printed arm"])
    ]
    author: Annotated[Text, Field(description="Who described the arm.", examples=["priya"])]
    license: Annotated[
        Text,
        Field(
            description="An SPDX licence name. It says what others may do with this folder.",
            examples=["CC0-1.0"],
        ),
    ]
    controller: Annotated[Controller, Field(description="What moves the arm.")]
    geometry: Annotated[Geometry, Field(description="Its shape.")]
    joints: Annotated[
        list[Joint],
        Field(min_length=2, max_length=8, description="In order, from the base to the gripper."),
    ]
    gripper: Annotated[Gripper, Field(description="Its hand.")]
    cameras: Annotated[list[Camera], Field(description="The cameras that belong to it.")] = []
    limits: Annotated[Limits, Field(description="What it may do as a whole.")]
    stop_mode: Annotated[
        Literal["hold", "release"],
        Field(description="After a stop, `hold` the position or `release` the motors."),
    ]
    power: Annotated[
        Text | None,
        Field(
            description="Which power supply it needs. ropaca doesn't show this yet.",
            examples=["5 V, 4 A or more"],
        ),
    ] = None

    @property
    def major_version(self) -> int:
        """Test results belong to a model and this number."""
        return major(self.profile_version)

    @model_validator(mode="after")
    def _check(self) -> Self:
        self._check_names()
        self._check_actuators()
        return self

    def _check_names(self) -> None:
        names = [*(joint.name for joint in self.joints), self.gripper.joint]
        for name, count in Counter(names).items():
            if count > 1:
                raise mistake(
                    f"{count} joints are called `{name}`.",
                    "Give each joint the name it has in the geometry file.",
                    "joints",
                )
        roles = [camera.role for camera in self.cameras]
        if len(set(roles)) != len(roles):
            raise mistake("Two cameras have the same role.", "Give each its own role.", "cameras")

    def _check_actuators(self) -> None:
        backend = self.controller.backend
        wanted = {"serial_bus": BusServo, "firmware": PwmServo}.get(backend)
        used: dict[tuple[str, int], str] = {}
        parts: list[tuple[str, Actuator | None, tuple[str | int, ...]]] = [
            (joint.name, joint.actuator, ("joints", index))
            for index, joint in enumerate(self.joints)
        ]
        parts.append(("the gripper", self.gripper.actuator, ("gripper",)))
        if backend == "firmware" and self.controller.board is None:
            raise mistake("The board is missing.", "Add `board: esp32`.", "controller")
        ros = self.controller.arm_controller and self.controller.gripper_controller
        if backend == "ros2" and not ros:
            raise mistake(
                "The names of its controllers in ROS are missing.",
                "Add `arm_controller` and `gripper_controller`. `ros2 control list_controllers` "
                "shows them.",
                "controller",
            )
        for name, actuator, where in parts:
            if wanted is None:
                if actuator is not None:
                    raise mistake(
                        f"{name} has an actuator, but the backend is `{backend}`.",
                        "Remove `actuator`, or change `controller: backend`.",
                        *where,
                        "actuator",
                    )
                continue
            if not isinstance(actuator, wanted):
                kind = "bus_servo" if wanted is BusServo else "pwm_servo"
                raise mistake(
                    f"{name} needs a `{kind}` actuator, because the backend is `{backend}`.",
                    f"Add `actuator: {{type: {kind}, ...}}`, or change `controller: backend`.",
                    *where,
                )
            if isinstance(actuator, BusServo):
                address = ("ID", actuator.id)
            elif actuator.pin is not None:
                address = ("pin", actuator.pin)
            else:
                address = ("channel", actuator.channel or 0)
            if address in used:
                raise mistake(
                    f"{name} and {used[address]} both use {address[0]} {address[1]}.",
                    "Give each servo its own.",
                    *where,
                    "actuator",
                )
            used[address] = name


PROFILE = TypeAdapter(Profile)


def load_profile(path: Path) -> Profile:
    """Raises FileError if anything is wrong with the file."""
    return files.read(path, PROFILE)
