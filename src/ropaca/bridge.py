"""What ropaca and its ROS 2 bridge say to each other. See ros/README.md.

ropaca never imports ROS, and the bridge never imports ropaca. So both sides have their own code for
these messages, and `ros/messages.json` has examples that both are tested with.
"""

from typing import Annotated, Any, Literal

from pydantic import Field, TypeAdapter, ValidationError, model_validator

from ropaca import protocol
from ropaca.protocol import Lines, Message, ParamValue, ProtocolError

VERSION = 1

# The controllers of ros2_control that the bridge can use. The second is only for grippers.
TRAJECTORIES = "joint_trajectory_controller/JointTrajectoryController"
GRIPPERS = (TRAJECTORIES, "parallel_gripper_action_controller/GripperActionController")

Number = Annotated[int, Field(ge=0)]
Names = Annotated[tuple[str, ...], Field(min_length=1)]
Positions = Annotated[tuple[float, ...], Field(min_length=1)]  # radians, or metres if it slides


# --- For both directions ----------------------------------------------------------------------


class Hello(Message):
    """The first message from each side. ropaca's has the key from the bridge's file."""

    kind: Literal["hello"] = "hello"
    protocol: int
    version: str  # of ropaca, or the name of the ROS version
    key: str = ""


class Done(Message):
    kind: Literal["done"] = "done"
    number: Number


class Refused(Message):
    kind: Literal["refused"] = "refused"
    number: Number
    code: str
    why: str  # a sentence for the user


# --- ropaca moves an arm that runs in ROS -----------------------------------------------------


class Look(Message):
    """What is there? The answer is a `Robot`."""

    kind: Literal["look"] = "look"
    number: Number


class Controller(Message):
    name: str
    type: str
    joints: tuple[str, ...]
    active: bool


class Robot(Message):
    kind: Literal["robot"] = "robot"
    number: Number
    urdf: str
    joints: tuple[str, ...]  # those that say where they are
    controllers: tuple[Controller, ...]
    simulated: bool  # as far as the bridge can tell


class Read(Message):
    """A file that the URDF names, such as a mesh. Only ROS knows where `package://` is."""

    kind: Literal["read"] = "read"
    number: Number
    file: str
    start: Number


class Piece(Message):
    """As much of the file as fits into one message, in base64."""

    kind: Literal["piece"] = "piece"
    number: Number
    data: str
    last: bool


class Use(Message):
    """Take these joints and controllers from now on."""

    kind: Literal["use"] = "use"
    number: Number
    joints: Names
    controller: str
    gripper: str  # its joint
    gripper_controller: str


class Where(Message):
    """Where is the arm? The answer is a `Here`, with the joints in the order of `Use`."""

    kind: Literal["where"] = "where"
    number: Number


class Here(Message):
    kind: Literal["here"] = "here"
    number: Number
    time: float  # when it was there, in seconds, from the arm's own clock
    age: Annotated[float, Field(ge=0)]  # seconds since the bridge heard of it
    joints: Positions
    gripper: float
    # Other nodes that can move the same arm. ropaca can't keep them from it.
    others: tuple[str, ...]


class Move(Message):
    """The next step, sent in every tick, and how the arm comes to rest if nothing follows.

    The postures are one tick apart. The arm should be in the first one now, and it stands still in
    the last one.
    """

    kind: Literal["move"] = "move"
    step: Number  # one more each time. A new movement begins with 0
    tick: Annotated[float, Field(gt=0, le=1)]
    path: Annotated[tuple[Positions, ...], Field(min_length=2)]
    gripper: float

    @model_validator(mode="after")
    def _same_joints(self) -> "Move":
        if len({len(posture) for posture in self.path}) > 1:
            raise ValueError("the postures have different numbers of joints")
        return self


class Stop(Message):
    """Nothing new goes to the arm after this. It is `Done` once the arm has come to rest."""

    kind: Literal["stop"] = "stop"
    number: Number


# --- ROS moves an arm that belongs to ropaca --------------------------------------------------


class OfferedSkill(Message):
    name: str
    description: str


class Offer(Message):
    """This arm can be used from ROS now. States follow, for as long as the connection lasts."""

    kind: Literal["offer"] = "offer"
    number: Number
    name: str
    urdf: str
    joints: Names
    gripper: str
    estimated: bool  # the arm can't say where it is, so its states are only what it was told
    simulated: bool
    moves: bool  # whether ROS may move it, or only watch
    skills: tuple[OfferedSkill, ...]


class State(Message):
    """Where the arm is, again and again. The joints are in the order of the `Offer`."""

    kind: Literal["state"] = "state"
    joints: Positions
    gripper: float


class Point(Message):
    time: Annotated[float, Field(ge=0)]  # seconds from the start
    joints: Positions
    speeds: tuple[float, ...]  # of each joint at that time, or none


class Follow(Message):
    """A whole trajectory. It is `Accepted` or `Refused` before anything moves."""

    kind: Literal["follow"] = "follow"
    number: Number
    points: Annotated[tuple[Point, ...], Field(min_length=1)]

    @model_validator(mode="after")
    def _in_order(self) -> "Follow":
        if len({len(point.joints) for point in self.points}) > 1:
            raise ValueError("the points have different numbers of joints")
        if {len(point.speeds) for point in self.points} not in ({0}, {len(self.points[0].joints)}):
            raise ValueError("either all points have a speed for each joint, or none has")
        if any(a.time >= b.time for a, b in zip(self.points, self.points[1:], strict=False)):
            raise ValueError("each point has to be later than the one before it")
        return self


class RunSkill(Message):
    """It is `Accepted` or `Refused` before anything moves."""

    kind: Literal["run"] = "run"
    number: Number
    skill: str
    params: dict[str, ParamValue]


class Accepted(Message):
    kind: Literal["accepted"] = "accepted"
    number: Number


class Progress(Message):
    kind: Literal["progress"] = "progress"
    number: Number
    text: str


class Cancel(Message):
    """An `Ended` follows once the arm stands still."""

    kind: Literal["cancel"] = "cancel"
    number: Number


class Ended(Message):
    kind: Literal["ended"] = "ended"
    number: Number
    success: bool
    code: str = ""
    why: str = ""


AnyMessage = Annotated[
    Hello
    | Done
    | Refused
    | Look
    | Robot
    | Read
    | Piece
    | Use
    | Where
    | Here
    | Move
    | Stop
    | Offer
    | State
    | Follow
    | RunSkill
    | Accepted
    | Progress
    | Cancel
    | Ended,
    Field(discriminator="kind"),
]
MESSAGE: TypeAdapter[Any] = TypeAdapter(AnyMessage)


def receive(stream: Lines) -> Any:
    """The next message, or None if the other side has gone. Raises ProtocolError."""
    data = protocol.receive(stream)
    if data is None:
        return None
    try:
        return MESSAGE.validate_python(data)
    except ValidationError as error:
        first = error.errors()[0]
        where = ".".join(map(str, first["loc"]))
        raise ProtocolError(f"A message is wrong at {where}: {first['msg']}.") from None
