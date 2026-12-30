"""What the runtime and a skill's worker say to each other.

The runtime gives the worker one job at a time. While it works, the worker asks for things and waits
for each answer, so there is never more than one message in flight. A message is one line of JSON on
the worker's own input and output. Images don't fit in a line, so they go through a shared memory
map, and a message says when one is ready.

Nothing here names a pin, a motor or a board, because a skill must not know about them.
"""

import json
import math
from typing import Annotated, Any, BinaryIO, Literal, Protocol, get_args

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, field_validator

from ropaca.frames import Quaternion
from ropaca.objects import SIDES, Colour, Shape
from ropaca.schemas.skill import FailureCode

VERSION = 2

# How far above a thing the hand stops before it comes straight down, unless the skill says so.
HOVER = 0.06

# Far larger than any real message. A line longer than this is a fault, not a message.
MAX_LINE = 1024 * 1024

# In metres. No arm on a table needs more, and an absurd number could keep ropaca busy for hours.
Place = Annotated[float, Field(ge=-10, le=10)]
Side = Annotated[float, Field(gt=0, le=1)]
Vector = tuple[Place, Place, Place]
Size = tuple[Side, Side, Side]  # length, width, height

Above = Annotated[float, Field(ge=0, le=1)]
Speed = Annotated[float, Field(ge=0.001, le=1)]
Opening = Annotated[float, Field(ge=0, le=1)]
ParamValue = str | float | int | bool


class Message(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, allow_inf_nan=False)


class Refused(Exception):
    """ropaca wouldn't do something, such as move to a place out of reach.

    A skill may catch this and try something else. Otherwise the run ends as a failure with `code`.
    """

    def __init__(self, code: FailureCode, why: str) -> None:
        self.code: FailureCode = code
        super().__init__(why)


# --- Things that messages carry ---------------------------------------------------------------


class Pose(Message):
    """A place for the tool, in the base frame. Without a rotation, any will do."""

    position: Vector
    rotation: Quaternion | None = None

    @field_validator("rotation")
    @classmethod
    def _has_a_direction(cls, rotation: Quaternion | None) -> Quaternion | None:
        if rotation is not None and not 1e-6 < math.hypot(*rotation) < 1e6:
            raise ValueError("a rotation is w, x, y and z, and they can't all be 0")
        return rotation

    def moved(self, x: float = 0, y: float = 0, z: float = 0) -> "Pose":
        a, b, c = self.position
        return Pose(position=(a + x, b + y, c + z), rotation=self.rotation)


class Target(Message):
    """An object that a camera can see."""

    colour: Colour
    shape: Shape
    position: Vector  # its centre
    size: Size
    turn: float = 0  # of its length, anticlockwise from straight ahead


class Grasp(Message):
    """Where the tool goes to hold something, worked out for this arm's gripper."""

    pose: Pose
    width: float  # how wide the thing is between the fingers
    opening: Opening = 1  # how far open the hand may be there, because of what stands around it


class RobotFacts(Message):
    """What a skill may know about the arm."""

    name: str
    joints: int
    reach: float
    max_opening: float
    payload: float
    cameras: tuple[str, ...]
    simulated: bool


class Result(Message):
    """How a run ended. `success` is None when nobody can tell."""

    success: bool | None
    code: FailureCode | None = None
    message: str = ""


class SceneObject(Message):
    """Something on the table. The exception is a pen: the gripper holds it from the beginning, and
    its height is how far it sticks out beyond the fingertips."""

    name: str
    colour: Colour
    shape: Shape | Literal["pen"]
    position: Vector
    size: Size
    turn: float = 0


def sized(shape: Shape, width: float) -> tuple[float, float, float]:
    """Length, width and height of a thing that is this wide."""
    length, _, height = SIDES[shape]
    return length * width, width, height * width


class Observation(Message):
    """What a policy gets to see: numbers without names or units, in the order it was trained with.
    The pictures are in the shared memory map, one after another. These are their shapes."""

    state: tuple[float, ...]
    images: dict[str, tuple[int, int, int]]  # from the camera's role


class Spot(Message):
    x: float
    y: float
    turn: float


# --- What a worker can ask for ----------------------------------------------------------------


class Request[Answer](Message):
    """A question from the worker. `Answer` is the type of the reply."""


class Find(Request[tuple[Target, ...]]):
    ask: Literal["vision.find"] = "vision.find"
    description: Annotated[str, Field(max_length=200)]


class TakeImage(Request[tuple[int, int, int]]):
    """The image itself is in the shared memory map. The answer is its shape."""

    ask: Literal["vision.image"] = "vision.image"
    camera: str


class PlanGrasp(Request[Grasp]):
    ask: Literal["grasp.top_down"] = "grasp.top_down"
    target: Target


class CanReach(Request[bool]):
    """Whether the arm can be there and, if `above` is given, come straight down on it."""

    ask: Literal["arm.can_reach"] = "arm.can_reach"
    pose: Pose
    above: Above = 0
    opening: Opening = 1


class Move(Request[None]):
    """Go to a pose, or to a point `above` it, with the hand at most this far open. The answer comes
    when the arm has arrived."""

    ask: Literal["arm.move"] = "arm.move"
    pose: Pose
    above: Above = 0
    opening: Opening = 1
    speed: Speed
    straight: bool = False


class PutDown(Request[None]):
    """Put what the hand holds on the table, or on something this high. Then let go and go up."""

    ask: Literal["arm.put_down"] = "arm.put_down"
    x: Place
    y: Place
    height: Annotated[float, Field(ge=0, le=1)] = 0
    turn: float | None = None  # of its length, like a target's
    speed: Speed


class Push(Request[None]):
    """Push a thing over the table, so that its middle ends up here."""

    ask: Literal["arm.push"] = "arm.push"
    target: Target
    x: Place
    y: Place
    speed: Speed


class Press(Request[None]):
    """Press on the top of a thing with closed fingers, and go up again."""

    ask: Literal["arm.press"] = "arm.press"
    target: Target
    depth: Annotated[float, Field(ge=0, le=0.02)]
    speed: Speed


class Draw(Request[None]):
    """Draw one line through all of these points, with a pen that sticks out this far."""

    ask: Literal["arm.draw"] = "arm.draw"
    points: Annotated[tuple[tuple[Place, Place], ...], Field(min_length=2, max_length=1000)]
    pen: Annotated[float, Field(ge=0, le=0.2)]
    speed: Speed


class GoHome(Request[None]):
    ask: Literal["arm.home"] = "arm.home"
    speed: Speed


class WhereIsTool(Request[Pose]):
    ask: Literal["arm.pose"] = "arm.pose"


class SetGripper(Request[None]):
    ask: Literal["gripper.set"] = "gripper.set"
    opening: Opening


class IsHolding(Request[bool | None]):
    ask: Literal["gripper.is_holding"] = "gripper.is_holding"


class Wait(Request[None]):
    """Time passes in the arm's world, which in a fast simulation isn't the computer's time."""

    ask: Literal["wait"] = "wait"
    seconds: Annotated[float, Field(ge=0, le=60)]


class WhatTime(Request[float]):
    """Seconds since the run began, in the arm's own time, like those of `Wait`."""

    ask: Literal["time"] = "time"


class CheckSuccess(Request[Result]):
    ask: Literal["check_success"] = "check_success"


class Log(Request[None]):
    ask: Literal["log"] = "log"
    text: Annotated[str, Field(max_length=2000)]


class FindSpot(Request[Spot]):
    """While building a scene: a random place where this arm can pick up a thing like this, or press
    it if it is a button.

    The runtime keeps it clear of all places in this scene that it knows. If the scene has already
    decided where the thing goes, that is `at`, and the answer is the same place.
    """

    ask: Literal["scene.spot"] = "scene.spot"
    shape: Shape
    size: Size
    at: Spot | None = None


class Act(Request[Observation | None]):
    """Do these actions, and say what there is to see then, or None if the time is up.

    Only for learned skills. No actions means to stand still for a moment, so asking for ever takes
    time too.
    """

    ask: Literal["policy.act"] = "policy.act"
    actions: Annotated[tuple[tuple[float, ...], ...], Field(max_length=1000)]


AnyRequest = Annotated[
    Find
    | TakeImage
    | PlanGrasp
    | CanReach
    | Move
    | PutDown
    | Push
    | Press
    | Draw
    | GoHome
    | WhereIsTool
    | SetGripper
    | IsHolding
    | Wait
    | WhatTime
    | CheckSuccess
    | Log
    | FindSpot
    | Act,
    Field(discriminator="ask"),
]


class Answer(Message):
    """The runtime's reply. Either a value, or the reason it wouldn't do it."""

    value: Any = None
    refused: FailureCode | None = None
    why: str = ""


# --- Jobs, and how they end -------------------------------------------------------------------


class BuildScene(Message):
    job: Literal["scene"] = "scene"
    file: str
    seed: int
    params: dict[str, ParamValue]


class RunSkill(Message):
    job: Literal["run"] = "run"
    params: dict[str, ParamValue]
    robot: RobotFacts


class LoadPolicy(Message):
    """Get a learned skill's model ready, before anything moves."""

    job: Literal["load"] = "load"
    folder: str
    images: dict[str, str]  # from a camera's role to the name the policy knows it by
    state: int  # how many numbers go in, and how many come out
    action: int
    device: str | None = None  # the fastest one if left out


class RunPolicy(Message):
    """Run the loaded policy. It isn't told anything about the arm."""

    job: Literal["policy"] = "policy"


Job = Annotated[BuildScene | RunSkill | LoadPolicy | RunPolicy, Field(discriminator="job")]


class Hello(Message):
    done: Literal["hello"] = "hello"
    protocol: int


class SceneBuilt(Message):
    done: Literal["scene"] = "scene"
    objects: tuple[SceneObject, ...]

    @field_validator("objects")
    @classmethod
    def _can_be_told_apart(cls, objects: tuple[SceneObject, ...]) -> tuple[SceneObject, ...]:
        if len({each.name for each in objects}) < len(objects):
            raise ValueError("two things on the table have the same name")
        return objects


class PolicyReady(Message):
    done: Literal["load"] = "load"
    device: str
    seconds: Annotated[tuple[float, ...], Field(min_length=1)]  # how long it thought, each time
    actions: Annotated[int, Field(ge=1)]  # how many it gives before it thinks again


class SkillFinished(Message):
    done: Literal["run"] = "run"
    result: Result


class Crashed(Message):
    """The skill's own code went wrong."""

    done: Literal["crashed"] = "crashed"
    error: str
    trace: str


Ending = Annotated[
    Hello | SceneBuilt | PolicyReady | SkillFinished | Crashed, Field(discriminator="done")
]

REQUEST: TypeAdapter[Any] = TypeAdapter(AnyRequest)
JOB: TypeAdapter[BuildScene | RunSkill | LoadPolicy | RunPolicy] = TypeAdapter(Job)
ENDING: TypeAdapter[Hello | SceneBuilt | PolicyReady | SkillFinished | Crashed] = TypeAdapter(
    Ending
)


class ProtocolError(Exception):
    """The other side sent something that isn't a valid message."""


def encode(message: Message) -> bytes:
    return message.model_dump_json().encode() + b"\n"


def send(stream: BinaryIO, message: Message) -> None:
    stream.write(encode(message))
    stream.flush()


class Lines(Protocol):
    def readline(self, most: int, /) -> bytes: ...


def receive(stream: Lines) -> dict[str, Any] | None:
    """The next message, not yet checked, or None if the other side has gone."""
    line = stream.readline(MAX_LINE + 1)
    if not line:
        return None
    if len(line) > MAX_LINE or not line.endswith(b"\n"):
        raise ProtocolError("The message was cut off or is far too long.")
    try:
        message = json.loads(line)
    except (ValueError, RecursionError):
        raise ProtocolError("The message isn't JSON.") from None
    if not isinstance(message, dict):
        raise ProtocolError("The message isn't an object.")
    return message


def answer_type(request: Request[Any]) -> TypeAdapter[Any]:
    """The type that a request's answer must have."""
    for parent in type(request).__mro__:
        arguments = getattr(parent, "__pydantic_generic_metadata__", {}).get("args")
        if arguments:
            return TypeAdapter(arguments[0])
    raise TypeError(f"{type(request).__name__} doesn't say what its answer is.")


ALL_REQUESTS: tuple[type[Request[Any]], ...] = get_args(get_args(AnyRequest)[0])
