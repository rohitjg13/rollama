"""A skill manifest says what a skill needs. It never mentions pins, motors or boards."""

import math
import re
from pathlib import Path
from typing import Annotated, Literal, Self

from packaging.specifiers import InvalidSpecifier, SpecifierSet
from pydantic import AfterValidator, Field, TypeAdapter, model_validator

from ropaca.objects import UnknownThing, parse
from ropaca.schemas import files
from ropaca.schemas.base import (
    Model,
    Pair,
    Positive,
    Range,
    RelativePath,
    Slug,
    Text,
    Version,
    inside_folder,
    mistake,
    radians,
)
from ropaca.schemas.profile import Feedback

# Options that `ropaca run` has for every skill. A parameter can't take one of these names.
RESERVED_OPTIONS = frozenset(
    {
        "approve",
        "arm",
        "device",
        "final",
        "headless",
        "help",
        "json",
        "out",
        "quiet",
        "record-video",
        "seed",
        "sim",
        "trials",
        "true-positions",
        "yes",
    }
)

# Seconds that a learned skill's arm gets to come to rest before it is judged.
AFTERWARDS = 5

# What a network gets and gives if it knows no joints, but only the hand: where the middle between
# the fingers is, in metres and in the base frame, the cosine and sine of four times its turn about
# the vertical, and how far it is open, from 0 to 1.
HAND = ["x", "y", "z", "turn_cos", "turn_sin", "gripper"]

FailureCode = Literal[
    "object_not_found",
    "out_of_reach",
    "grasp_missed",
    "dropped",
    "collision_risk",
    "timeout",
    "stopped_by_user",
    "hardware_fault",
]


def _specifier(text: str) -> str:
    try:
        SpecifierSet(text)
    except InvalidSpecifier:
        raise mistake(f"`{text}` isn't a version range.", 'Write one like ">=0.1,<0.2".') from None
    return text


def _pinned(weights: str) -> str:
    if weights.startswith("./"):
        return inside_folder(weights)
    if not re.fullmatch(r"[\w.-]+/[\w.-]+@[0-9a-f]{40}", weights):
        raise mistake(
            "The weights aren't pinned to an exact commit.",
            "Write `owner/repository@` and then all 40 characters of the commit hash. If they are "
            "in the skill's own folder, write `./weights`.",
        )
    return weights


class GripperNeeds(Model):
    type: Annotated[
        Literal["two_finger", "parallel", "pivot"],
        Field(
            description="`two_finger` accepts any gripper that holds things between two fingers. "
            "Ask for `parallel` or `pivot` only if the skill depends on how the fingers move."
        ),
    ] = "two_finger"
    min_opening_mm: Annotated[
        Positive, Field(description="How far the fingers have to open.", examples=[35])
    ]

    @property
    def min_opening(self) -> float:
        return self.min_opening_mm / 1000


class Region(Model):
    """Where the tool must be able to work: part of a ring on the table, in front of the arm."""

    shape: Annotated[Literal["table_arc"], Field(description="So far there is only this one.")]
    radius_mm: Annotated[
        Range,
        Field(
            description="From and to how far away, from the middle of the arm's base.",
            examples=[[170, 300]],
        ),
    ]
    angle_deg: Annotated[
        Range,
        Field(description="From the arm's right (negative) to its left.", examples=[[-45, 45]]),
    ] = (-45, 45)
    height_mm: Annotated[
        Range, Field(description="From and to how high above the table.", examples=[[0, 80]])
    ]
    approach: Annotated[
        Literal["down", "any"], Field(description="Which way the gripper must point.")
    ]
    tilt_tolerance_deg: Annotated[
        float,
        Field(
            ge=0,
            le=90,
            description="How far the gripper may lean away from the angle that the skill asks for.",
            examples=[15],
        ),
    ] = 15

    @property
    def radius(self) -> tuple[float, float]:
        return self.radius_mm[0] / 1000, self.radius_mm[1] / 1000

    @property
    def height(self) -> tuple[float, float]:
        return self.height_mm[0] / 1000, self.height_mm[1] / 1000

    @property
    def angle(self) -> tuple[float, float]:
        return radians(self.angle_deg)

    @property
    def tilt_tolerance(self) -> float:
        return math.radians(self.tilt_tolerance_deg)

    @model_validator(mode="after")
    def _check(self) -> Self:
        if self.radius_mm[0] < 0:
            raise mistake("A radius can't be negative.", "Start from 0 or more.", "radius_mm")
        if self.angle_deg[0] < -180 or self.angle_deg[1] > 180:
            raise mistake("Angles go from -180 to 180.", "Make them smaller.", "angle_deg")
        return self


class CameraNeeds(Model):
    role: Annotated[
        Slug,
        Field(
            description="What the camera is for. The arm's profile has to use the same word.",
            examples=["front"],
        ),
    ]
    min_width: Annotated[
        int,
        Field(ge=1, description="How many pixels wide its pictures are, at least.", examples=[640]),
    ] = 640
    min_height: Annotated[
        int,
        Field(ge=1, description="How many pixels high they are, at least.", examples=[480]),
    ] = 480


class Compute(Model):
    ram_gb: Annotated[
        Positive, Field(description="How much memory the computer needs.", examples=[2])
    ] = 2
    gpu: Annotated[
        Literal["none", "helpful", "required"], Field(description="Whether a GPU is needed.")
    ] = "none"


class Requires(Model):
    min_joints: Annotated[
        int,
        Field(
            ge=2,
            le=8,
            description="How many joints the arm has at least, without the gripper.",
            examples=[5],
        ),
    ]
    gripper: Annotated[
        GripperNeeds | None,
        Field(description="What the gripper has to be like, if the skill needs one."),
    ] = None
    payload_g: Annotated[
        float, Field(ge=0, description="How heavy the heaviest thing is.", examples=[30])
    ] = 0
    region: Annotated[Region | None, Field(description="Where the hand must be able to work.")] = (
        None
    )
    cameras: Annotated[
        list[CameraNeeds], Field(description="The cameras that it looks through.")
    ] = []
    feedback: Annotated[
        Feedback, Field(description="What the arm's motors must be able to report, at least.")
    ] = "none"
    compute: Annotated[Compute, Field(description="What the computer needs.")] = Compute()

    @property
    def payload(self) -> float:
        return self.payload_g / 1000


class Action(Model):
    """What a policy's numbers mean. See docs/conventions.md."""

    space: Annotated[
        Literal["joint", "ee"],
        Field(
            description="`joint`: angles of the joints. `ee`: where the hand goes, which can mean "
            "the same on other arms."
        ),
    ]
    mode: Annotated[
        Literal["absolute", "relative", "delta"],
        Field(
            description="`absolute`: where to go. `relative`: how far from where the arm was when "
            "the policy looked. `delta`: how far from the action before. So far, only `absolute` "
            "runs."
        ),
    ]
    frame: Annotated[
        Literal["base", "tool"] | None,
        Field(
            description="Only for `ee`: what the numbers are measured from. So far, only `base` "
            "runs.",
            examples=["base"],
        ),
    ] = None
    rotation: Annotated[
        Literal["rotvec", "quarter_turn"] | None,
        Field(
            description="Only for `ee`: how they say which way. `quarter_turn`: only how far the "
            "hand is turned about the vertical. After 90 degrees it looks the same again, as a "
            "cube does, and each arm takes the turn that is easiest for it. So far, only this one "
            "runs.",
            examples=["quarter_turn"],
        ),
    ] = None
    follows: Annotated[
        bool,
        Field(
            description="Only for `quarter_turn`: whether the hand's place goes along with a cube "
            "that a closing finger pushes. That matters for putting it down again, on arms like "
            "the SO-101, where only one finger moves. It has to be the same as in the examples."
        ),
    ] = False
    rate_hz: Annotated[
        Positive, Field(le=50, description="How many actions a second.", examples=[10])
    ]
    seconds: Annotated[
        Positive,
        Field(
            le=600,
            description="How long the policy moves the arm. It can't say itself that it is done.",
            examples=[15],
        ),
    ]

    @model_validator(mode="after")
    def _check(self) -> Self:
        if self.space == "ee" and not (self.frame and self.rotation):
            raise mistake(
                "An `ee` action needs a frame and a rotation.",
                "Add `frame: base` and `rotation: quarter_turn`.",
            )
        if self.space == "joint" and (self.frame or self.rotation):
            raise mistake(
                "Joint angles have no frame or rotation.", "Remove `frame` and `rotation`."
            )
        if self.follows and self.rotation != "quarter_turn":
            raise mistake("Only a hand with a place can follow a cube.", "Remove it.", "follows")
        return self


class Param(Model):
    """An option of the skill. It becomes a command-line option."""

    type: Annotated[
        Literal["string", "number", "integer", "boolean"],
        Field(description="Text, any number, a whole number, or yes and no."),
    ]
    required: Annotated[bool, Field(description="Whether nobody can leave it out.")] = False
    default: Annotated[
        str | float | int | bool | None,
        Field(
            description="What it is if someone leaves it out. Without `required`, it has to be "
            "there.",
            examples=[0.5],
        ),
    ] = None
    min: Annotated[
        float | None, Field(description="The smallest number that is allowed.", examples=[0.1])
    ] = None
    max: Annotated[
        float | None, Field(description="The largest number that is allowed.", examples=[1.0])
    ] = None
    choices: Annotated[
        list[str] | None,
        Field(
            description="Only for a `string`: the texts that are allowed.",
            examples=[["star", "heart"]],
        ),
    ] = None
    help: Annotated[
        Text, Field(description="What it does. `--help` shows this.", examples=["What to pick up"])
    ]

    def check(self, value: object) -> str | None:
        """Why this value isn't allowed, or None if it is."""
        kinds: dict[str, tuple[type, ...]] = {
            "string": (str,),
            "number": (int, float),
            "integer": (int,),
            "boolean": (bool,),
        }
        if not isinstance(value, kinds[self.type]) or (
            isinstance(value, bool) and self.type != "boolean"
        ):
            return f"It should be a {self.type}."
        if isinstance(value, float) and not math.isfinite(value):
            return "It should be an ordinary number."
        if isinstance(value, int | float) and not isinstance(value, bool):
            if self.min is not None and value < self.min:
                return f"It can't be less than {self.min:g}."
            if self.max is not None and value > self.max:
                return f"It can't be more than {self.max:g}."
        if self.choices is not None and value not in self.choices:
            return f"It should be one of: {', '.join(self.choices)}."
        return None

    @model_validator(mode="after")
    def _check(self) -> Self:
        if self.type not in ("number", "integer") and (self.min, self.max) != (None, None):
            raise mistake("Only numbers can have `min` and `max`.", "Remove them.")
        if self.type != "string" and self.choices is not None:
            raise mistake("Only a string can have `choices`.", "Remove them.", "choices")
        if self.required and self.default is not None:
            raise mistake(
                "A required option can't have a default.", "Remove `required` or `default`."
            )
        if not self.required and self.default is None:
            raise mistake(
                "This option isn't required, and it has no default.",
                "Add a `default`, or `required: true`.",
            )
        if self.default is not None and (wrong := self.check(self.default)):
            raise mistake(f"The default isn't allowed. {wrong}", "Change it.", "default")
        return self


class Setup(Model):
    """Shown to the user before the skill runs."""

    text: Annotated[
        Text,
        Field(
            description="What to do first, in words.",
            examples=["Put a cube of 2 to 3 cm on the table."],
        ),
    ]
    image: Annotated[
        RelativePath | None,
        Field(
            description="A picture of that, in the skill's folder. Nothing shows it yet.",
            examples=["table.png"],
        ),
    ] = None


class Simulation(Model):
    supported: Annotated[bool, Field(description="Whether the skill can be simulated.")]
    scene: Annotated[
        RelativePath | None,
        Field(
            description="The file that sets the table. It has to be there if `supported` is true.",
            examples=["scene.py"],
        ),
    ] = None

    @model_validator(mode="after")
    def _check(self) -> Self:
        if self.supported and self.scene is None:
            raise mistake("There is no scene to simulate.", "Add `scene: scene.py`.")
        return self


def _described(words: str) -> str:
    if not re.fullmatch(r"\{\w+\}", words):
        try:
            parse(words)
        except UnknownThing as error:
            raise mistake(str(error), "Or name an option in braces, such as `{object}`.") from None
    return words


Described = Annotated[
    str,
    AfterValidator(_described),
    Field(
        description="A thing, or an option of the skill that names one.",
        examples=["red cube", "{object}"],
    ),
]


class Area(Model):
    """A rectangle on the table. The middle of the arm's base is 0, 0."""

    x_mm: Annotated[Range, Field(description="Forward from the arm.", examples=[[150, 250]])]
    y_mm: Annotated[
        Range, Field(description="To its left, and negative to its right.", examples=[[50, 150]])
    ]


WHICH = Field(description="What has to be true at the end.")


class _Success(Model):
    """How ropaca tells whether a run worked. The skill itself has no say in it."""

    timeout_s: Annotated[
        Positive,
        Field(
            le=600,
            description="After this many seconds the run ends as a failure, wherever it is.",
            examples=[30],
        ),
    ]


class Completed(_Success):
    """The skill ran to its end. That is all this says."""

    check: Annotated[Literal["completed"], WHICH]


class ObjectLifted(_Success):
    """The arm holds it up."""

    check: Annotated[Literal["object_lifted"], WHICH]
    object: Described


class ObjectInArea(_Success):
    """Everything that is named here lies completely in its area, and the arm has let go of it."""

    check: Annotated[Literal["object_in_area"], WHICH]
    areas: Annotated[
        dict[Described, Area],
        Field(min_length=1, description="Each thing, and the rectangle where it belongs."),
    ]
    some_may_be_missing: Annotated[
        bool,
        Field(
            description="Whether it is fine if some of them, but not all, aren't there when the "
            "run begins."
        ),
    ] = False


class ObjectsStacked(_Success):
    """They stand on each other, and the arm has let go of them."""

    check: Annotated[Literal["objects_stacked"], WHICH]
    order: Annotated[
        list[Described],
        Field(
            min_length=2,
            description="From the bottom up.",
            examples=[["blue cube", "red cube"]],
        ),
    ]


class ObjectsInRow(_Success):
    """They lie in a straight line, close together, and the arm has let go of them."""

    check: Annotated[Literal["objects_in_row"], WHICH]
    objects: Annotated[
        list[Described],
        Field(
            min_length=3,
            description="In any order. Name each one.",
            examples=[["red cube", "green cube", "blue cube"]],
        ),
    ]


class ObjectsTouched(_Success):
    """The arm touched them for the first time in this order, and touched nothing else."""

    check: Annotated[Literal["objects_touched"], WHICH]
    order: Annotated[
        list[Described],
        Field(
            min_length=1,
            description="The first to be touched comes first.",
            examples=[["red cube", "green cube"]],
        ),
    ]

    @model_validator(mode="after")
    def _check(self) -> Self:
        if len(set(self.order)) < len(self.order):
            raise mistake("Only the first touch counts.", "Name each thing once.", "order")
        return self


class ButtonsPressed(_Success):
    """The arm pressed them in this order, each as often as it is named, and no others."""

    check: Annotated[Literal["buttons_pressed"], WHICH]
    order: Annotated[
        list[Described],
        Field(
            min_length=1,
            description="The first to be pressed comes first. The same one can come again.",
            examples=[["red button"]],
        ),
    ]

    @model_validator(mode="after")
    def _check(self) -> Self:
        for words in self.order:
            if "{" not in words and parse(words).shape != "button":
                raise mistake(f"Nobody can press a {words}.", 'For example, "red button".', "order")
        return self


Line = Annotated[list[Pair], Field(min_length=2)]


class LinesDrawn(_Success):
    """There is a line on the table wherever one should be, and nowhere else."""

    check: Annotated[Literal["lines_drawn"], WHICH]
    drawings: Annotated[
        dict[Slug, list[Line]],
        Field(
            min_length=1,
            description="Each drawing has a name and one or more lines. A line goes through points "
            "in millimetres: forward from the middle of the arm's base, and to its left.",
            examples=[{"corner": [[[200, 0], [250, 0], [250, 40]]]}],
        ),
    ]
    drawing: Annotated[
        str | None,
        Field(
            description="The name of the right one, or an option of the skill with that name. Only "
            "needed if there are several.",
            examples=["{shape}"],
        ),
    ] = None
    within_mm: Annotated[
        Positive,
        Field(le=5, description="How far a line may be from where it should be. At most 5."),
    ] = 5

    @model_validator(mode="after")
    def _check(self) -> Self:
        names = ", ".join(self.drawings)
        if self.drawing is None and len(self.drawings) > 1:
            raise mistake(
                "There are several drawings, and nothing says which one is right.",
                "Add `drawing`, with an option in braces or one of these names: " + names + ".",
            )
        if (
            self.drawing is not None
            and not re.fullmatch(r"\{\w+\}", self.drawing)
            and self.drawing not in self.drawings
        ):
            raise mistake(
                f"There is no drawing called `{self.drawing}`.", f"There are: {names}.", "drawing"
            )
        return self


Success = Annotated[
    Completed
    | ObjectLifted
    | ObjectInArea
    | ObjectsStacked
    | ObjectsInRow
    | ObjectsTouched
    | ButtonsPressed
    | LinesDrawn,
    Field(discriminator="check"),
]


def named(success: Success) -> list[str]:
    """What the check names, still with its options in braces."""
    match success:
        case ObjectInArea():
            return list(success.areas)
        case ObjectsStacked() | ObjectsTouched() | ButtonsPressed():
            return success.order
        case ObjectsInRow():
            return success.objects
        case ObjectLifted():
            return [success.object]
        case LinesDrawn(drawing=str(name)):
            return [name]
    return []


class ModelInputs(Model):
    images: Annotated[
        dict[Slug, Text],
        Field(
            description="From a camera's role to the name the policy knows it by.",
            examples=[{"front": "observation.images.front"}],
        ),
    ]
    state: Annotated[
        list[Text],
        Field(
            min_length=1,
            description="The joints and `gripper` in the policy's input, in order. With "
            f"`rotation: quarter_turn` it is always `[{', '.join(HAND)}]`.",
            examples=[["base", "shoulder", "elbow", "wrist", "gripper"]],
        ),
    ]


class ModelOutputs(Model):
    action: Annotated[
        list[Text],
        Field(
            min_length=1,
            description="The same for the policy's output.",
            examples=[["base", "shoulder", "elbow", "wrist", "gripper"]],
        ),
    ]


class PolicyModel(Model):
    runtime: Annotated[
        Literal["lerobot"],
        Field(description="What runs the network. So far there is only LeRobot."),
    ]
    policy: Annotated[Text, Field(description="The kind of network.", examples=["act"])]
    weights: Annotated[
        str,
        AfterValidator(_pinned),
        Field(
            description="`owner/repository@` and a full commit hash on Hugging Face, or a folder "
            "inside the skill, such as `./weights`.",
            examples=["./weights"],
        ),
    ]
    # A checkpoint stores sizes and normalisation, but not the order of its joints or their units.
    # Without these, a policy for one arm would load and run on another without any complaint.
    joint_units: Annotated[
        Literal["degrees", "radians", "percent"] | None,
        Field(
            description="Only for `space: joint`, and needed there. `percent` is -100 to 100 over "
            "each joint's range, as in older datasets. The gripper always goes from 0 (closed) to "
            "100 (open). A joint is at 0 where the arm's profile says, which isn't where LeRobot's "
            "own calibration puts it. So far, `percent` doesn't run.",
            examples=["degrees"],
        ),
    ] = None
    inputs: Annotated[ModelInputs, Field(description="What the network gets.")]
    outputs: Annotated[ModelOutputs, Field(description="What comes out of it.")]


class TrainedOn(Model):
    arms: Annotated[
        list[Slug],
        Field(
            min_length=1,
            description="The kinds of arm that made the examples. The skill only runs on these, "
            "but with `space: ee` it can try any arm that fits, in simulation.",
            examples=[["so101"]],
        ),
    ]
    episodes: Annotated[int, Field(ge=1, description="How many examples.", examples=[50])]
    simulated: Annotated[
        bool, Field(description="Whether all its pictures came from a simulation.")
    ]
    reference_images: Annotated[
        dict[Slug, RelativePath],
        Field(
            description="From a camera's role to a picture from the training, in the skill's "
            "folder. Before a run on a real arm, people see it over what their camera sees.",
            examples=[{"front": "front.png"}],
        ),
    ] = {}
    area: Annotated[
        Area | None,
        Field(
            description="Only for `space: ee`, and needed there: the part of the table that the "
            "network knows. It never gets the camera's own picture, but always one of this part, "
            "seen from in front and above, without the arm."
        ),
    ] = None
    remembers: Annotated[
        bool,
        Field(
            description="Only with an `area`. Whether its pictures showed what the arm hides as it "
            "was last seen, and not as an empty table. It has to be the same as in the examples."
        ),
    ] = False


class TestedOn(Model):
    """How often it worked there, in simulation. Take the numbers from tests that you have run."""

    trials: Annotated[int, Field(ge=1, description="How often it was tried.", examples=[100])]
    successes: Annotated[int, Field(ge=0, description="How often it worked.", examples=[62])]

    @model_validator(mode="after")
    def _check(self) -> Self:
        if self.successes > self.trials:
            raise mistake("It can't have worked more often than it was tried.", "Count again.")
        return self


class Finetune(Model):
    supported: Annotated[bool, Field(description="Whether others may train it further.")]
    suggested_demos: Annotated[
        int | None,
        Field(
            ge=1,
            description="How many new examples that takes, if you know. Nothing shows it yet.",
            examples=[50],
        ),
    ] = None


class _Skill(Model):
    schema_version: Annotated[
        Literal[1], Field(description="Of this format. So far there is only 1.", examples=[1])
    ]
    name: Annotated[
        Slug,
        Field(description="Lower-case letters, digits and single hyphens.", examples=["pick-cube"]),
    ]
    version: Annotated[
        Version,
        Field(
            description="Three numbers, such as 1.0.0. Every change that others get needs a "
            "higher one.",
            examples=["0.1.0"],
        ),
    ]
    description: Annotated[
        Text,
        Field(
            max_length=200,
            description="What it does, in one line.",
            examples=["Pick up a coloured cube"],
        ),
    ]
    license: Annotated[
        Text,
        Field(
            description="An SPDX licence name. It says what others may do with the skill.",
            examples=["Apache-2.0"],
        ),
    ]
    sdk: Annotated[
        str,
        AfterValidator(_specifier),
        Field(
            description="Which SDK versions it works with. The SDK is what `skill.py` "
            "imports, and has a version of its own.",
            examples=[">=0.1,<0.2"],
        ),
    ]
    tags: Annotated[
        list[Slug],
        Field(description="Words that a search finds it by.", examples=[["pick", "fun"]]),
    ] = []
    requires: Annotated[Requires, Field(description="What an arm must have.")]
    params: Annotated[
        dict[str, Param],
        Field(description="Its options, by name. `drop_height` becomes `--drop-height`."),
    ] = {}
    setup: Annotated[
        Setup | None, Field(description="What people do before it runs on a real arm.")
    ] = None
    simulation: Annotated[Simulation, Field(description="Whether and how it is simulated.")]
    success: Annotated[Success, Field(description="How to tell whether it worked.")]

    @model_validator(mode="after")
    def _check_params(self) -> Self:
        for name in self.params:
            if not re.fullmatch(r"[a-z][a-z0-9_]*", name):
                raise mistake(
                    f"`{name}` can't be the name of an option.",
                    "Use lower-case letters, digits and underscores, such as `drop_height`.",
                    "params",
                    name,
                )
            if name.replace("_", "-") in RESERVED_OPTIONS:
                raise mistake(
                    f"There is already an option called `--{name.replace('_', '-')}`.",
                    "Choose another name.",
                    "params",
                    name,
                )
        for words in named(self.success):
            option = words.strip("{}")
            if words.startswith("{") and (
                option not in self.params or self.params[option].type != "string"
            ):
                raise mistake(
                    f"The check names `{words}`, and there is no such option with words in it.",
                    f"Add `{option}` to `params`, as a string.",
                    "success",
                )
            if words.startswith("{") and isinstance(self.success, LinesDrawn):
                drawings = self.success.drawings
                if not set(self.params[option].choices or [""]) <= set(drawings):
                    raise mistake(
                        f"Not every value of `{words}` is the name of a drawing.",
                        f"Give that option these `choices`: {', '.join(drawings)}.",
                        "success",
                    )
        return self


KIND = "`coded`: a program in `skill.py`. `learned`: a neural network."


class CodedSkill(_Skill):
    """A skill written in Python, in `skill.py` beside this file."""

    kind: Annotated[Literal["coded"], Field(description=KIND)]


class LearnedSkill(_Skill):
    """A skill that runs a trained neural network."""

    kind: Annotated[Literal["learned"], Field(description=KIND)]
    action: Annotated[Action, Field(description="What the network's answers mean.")]
    model: Annotated[PolicyModel, Field(description="The network itself.")]
    trained_on: Annotated[TrainedOn, Field(description="What it has learned from.")]
    tested_on: Annotated[
        dict[Slug, TestedOn],
        Field(
            description="From a kind of arm to how often the skill worked there, only in "
            "simulation. With `space: ee`, it may move a real arm of a kind that it didn't learn "
            "on if it worked in at least half of 20 or more trials, here or in the user's own.",
            examples=[{"my-arm": {"trials": 100, "successes": 62}}],
        ),
    ] = {}
    finetune: Annotated[
        Finetune | None, Field(description="What to know before training it further.")
    ] = None

    @model_validator(mode="after")
    def _check(self) -> Self:
        if self.success.timeout_s < self.action.seconds + AFTERWARDS:
            raise mistake(
                "The time would be up before anyone could look at the result.",
                f"Make `timeout_s` at least {self.action.seconds + AFTERWARDS:g}.",
                "success",
                "timeout_s",
            )
        if self.params:
            raise mistake("The model never hears of any options.", "Leave this out.", "params")
        if self.action.space == "joint" and self.model.joint_units is None:
            raise mistake("`joint_units` is missing.", "Add `joint_units: degrees`.", "model")
        for name in ("area", "remembers"):
            if self.action.space == "joint" and getattr(self.trained_on, name):
                raise mistake(
                    "A network that knows its arm's joints gets the camera's own pictures.",
                    "Leave this out.",
                    "trained_on",
                    name,
                )
        if self.action.rotation == "quarter_turn":
            self._check_hand()
        needed = {camera.role for camera in self.requires.cameras}
        for role in self.model.inputs.images:
            if role not in needed:
                raise mistake(
                    f"The model sees through the {role} camera, and `requires` doesn't name it.",
                    "Add it to `cameras` there.",
                    "requires",
                )
        for role in self.trained_on.reference_images:
            if role not in self.model.inputs.images:
                raise mistake(
                    f"The model doesn't see through the {role} camera.",
                    "Name one that is in its `images`.",
                    "trained_on",
                    "reference_images",
                )
        return self

    def _check_hand(self) -> None:
        """For a network that only knows the hand."""
        model, trained_on = self.model, self.trained_on
        for name, numbers in (("inputs", model.inputs.state), ("outputs", model.outputs.action)):
            if numbers != HAND:
                raise mistake(
                    "With `rotation: quarter_turn`, the numbers are always the same.",
                    f"Write `[{', '.join(HAND)}]`.",
                    "model",
                    name,
                )
        if model.joint_units:
            raise mistake("There are no joints here.", "Leave this out.", "model", "joint_units")
        if len(model.inputs.images) != 1:
            raise mistake("It can only see through one camera.", "Name one.", "model", "inputs")
        if trained_on.area is None:
            raise mistake(
                "`area` is missing, so nobody knows which part of the table it learned to look at.",
                "Add it, such as `area: {x_mm: [60, 440], y_mm: [-320, 320]}`.",
                "trained_on",
            )
        if trained_on.reference_images:
            raise mistake(
                "It never gets the camera's own picture, so there is nothing to compare.",
                "Leave this out.",
                "trained_on",
                "reference_images",
            )


Skill = CodedSkill | LearnedSkill
SKILL: TypeAdapter[Skill] = TypeAdapter(Annotated[Skill, Field(discriminator="kind")])


def load_skill(path: Path) -> Skill:
    """Raises FileError if anything is wrong with the file."""
    return files.read(path, SKILL)
