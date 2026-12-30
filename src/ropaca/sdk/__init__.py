"""What a skill author uses.

    from ropaca.sdk import Context, Result, skill

    @skill
    def pick_cube(ctx: Context, object: str, speed: float) -> Result:
        ...

Positions are in metres, in the base frame: the origin is on the table under the arm's first axis,
+x points forward, +y left and +z up. Speeds go from 0 to 1, where 1 is as fast as this arm is
allowed.
"""

from collections.abc import Callable, Iterable
from typing import Any, Protocol

import numpy as np
from numpy.typing import NDArray

from ropaca import protocol
from ropaca.objects import Colour
from ropaca.protocol import Grasp, Pose, Refused, Result, RobotFacts, Target
from ropaca.schemas.skill import FailureCode

# What a manifest's `sdk` range is compared with. A change that breaks skills raises the second
# number until 1.0, and the first one after that.
VERSION = "0.1.2"

__all__ = [
    "VERSION",
    "Context",
    "Grasp",
    "Pose",
    "Refused",
    "Result",
    "RobotFacts",
    "Target",
    "World",
    "scene",
    "skill",
]


class Runtime(Protocol):
    """The other side of the SDK. A skill never uses this directly."""

    def ask[Answer](self, request: protocol.Request[Answer]) -> Answer: ...

    def image(self, shape: tuple[int, int, int]) -> NDArray[np.uint8]: ...


def _place(target: Pose | Grasp) -> tuple[Pose, float]:
    """Where to go, and how far open the hand may be there."""
    return (target.pose, target.opening) if isinstance(target, Grasp) else (target, 1)


class Arm:
    def __init__(self, runtime: Runtime) -> None:
        self._ask = runtime.ask

    @property
    def pose(self) -> Pose:
        """Where the tool is now."""
        return self._ask(protocol.WhereIsTool())

    def can_reach(self, target: Pose | Grasp) -> bool:
        """Whether `move_to` would work from here. For a grasp: `move_above`, and then `move_to`."""
        above = protocol.HOVER if isinstance(target, Grasp) else 0
        pose, opening = _place(target)
        return self._ask(protocol.CanReach(pose=pose, above=above, opening=opening))

    def move_to(self, target: Pose | Grasp, speed: float = 0.5) -> None:
        """Go there. The arm goes straight to a grasp, so that it doesn't knock the object over."""
        self._move(target, speed, straight=isinstance(target, Grasp))

    def move_line(self, target: Pose | Grasp, speed: float = 0.5) -> None:
        """Go there in a straight line."""
        self._move(target, speed, straight=True)

    def move_above(
        self, target: Pose | Grasp, speed: float = 0.5, height: float = protocol.HOVER
    ) -> None:
        """Go to a point above it. The gripper may tilt here if that helps the arm reach."""
        self._move(target, speed, above=height)

    def _move(
        self, target: Pose | Grasp, speed: float, above: float = 0, straight: bool = False
    ) -> None:
        pose, opening = _place(target)
        self._ask(
            protocol.Move(pose=pose, above=above, opening=opening, speed=speed, straight=straight)
        )

    def lift(self, height: float, speed: float = 0.5) -> None:
        """Go straight up. The gripper may tilt on the way if the arm can't avoid it."""
        x, y, z = self.pose.position
        self.move_line(Pose(position=(x, y, z + height)), speed)

    def home(self, speed: float = 0.5) -> None:
        self._ask(protocol.GoHome(speed=speed))

    def put_down(
        self,
        place: tuple[float, float] | Target,
        turn: float | None = None,
        speed: float = 0.5,
    ) -> None:
        """Put down what the hand holds, let go, and go up again.

        `place` is where its middle goes on the table, or the thing that it goes on top of. `turn`
        is the direction of its length. Without it, the arm chooses.
        """
        if isinstance(place, Target):
            x, y, middle = place.position
            height = middle + place.size[2] / 2
        else:
            (x, y), height = place, 0
        self._ask(protocol.PutDown(x=x, y=y, height=height, turn=turn, speed=speed))

    def push(self, target: Target, to: tuple[float, float], speed: float = 0.3) -> None:
        """Push it over the table in a straight line, until its middle is at `to`.

        It never ends up exactly there. Look again, and push again if that matters.
        """
        x, y = to
        self._ask(protocol.Push(target=target, x=x, y=y, speed=speed))

    def press(self, target: Target, depth: float = 0.005, speed: float = 0.3) -> None:
        """Press on it from above with closed fingers, `depth` further down than its top."""
        self._ask(protocol.Press(target=target, depth=depth, speed=speed))

    def draw(
        self, points: Iterable[tuple[float, float]], pen: float = 0.04, speed: float = 0.3
    ) -> None:
        """Draw one line on the table through all of these points, and lift the pen.

        The gripper has to hold a pen that sticks out `pen` metres beyond its fingertips.
        """
        self._ask(protocol.Draw(points=tuple(points), pen=pen, speed=speed))


class Gripper:
    def __init__(self, runtime: Runtime) -> None:
        self._ask = runtime.ask

    def set(self, opening: float) -> None:
        """0 is closed and 1 is open."""
        self._ask(protocol.SetGripper(opening=opening))

    def open(self) -> None:
        self.set(1)

    def close(self) -> None:
        self.set(0)

    def is_holding(self) -> bool | None:
        """None means that this arm can't tell. Don't treat that as yes."""
        return self._ask(protocol.IsHolding())


class Vision:
    def __init__(self, runtime: Runtime) -> None:
        self._runtime = runtime

    def find_all(self, description: str) -> list[Target]:
        """Everything that matches, such as every `red cube`, nearest first."""
        return list(self._runtime.ask(protocol.Find(description=description)))

    def find(self, description: str) -> Target | None:
        """The nearest match, or None."""
        return next(iter(self.find_all(description)), None)

    def is_visible(self, description: str) -> bool:
        return self.find(description) is not None

    def image(self, camera: str = "front") -> NDArray[np.uint8]:
        """RGB, height x width x 3."""
        return self._runtime.image(self._runtime.ask(protocol.TakeImage(camera=camera)))


class Grasping:
    def __init__(self, runtime: Runtime) -> None:
        self._ask = runtime.ask

    def top_down(self, target: Target) -> Grasp:
        """How this arm's gripper should pick up the target from above."""
        return self._ask(protocol.PlanGrasp(target=target))


class Context:
    """Everything a skill can do."""

    def __init__(self, runtime: Runtime, robot: RobotFacts) -> None:
        self._ask = runtime.ask
        self.robot = robot
        self.arm = Arm(runtime)
        self.gripper = Gripper(runtime)
        self.vision = Vision(runtime)
        self.grasp = Grasping(runtime)

    def log(self, text: str) -> None:
        self._ask(protocol.Log(text=text[:2000]))

    def wait(self, seconds: float) -> None:
        """Use this and not `time.sleep`, which means nothing to a simulation."""
        self._ask(protocol.Wait(seconds=seconds))

    @property
    def time(self) -> float:
        """Seconds since the run began. Like `wait`, this goes by the arm's own time."""
        return self._ask(protocol.WhatTime())

    def fail(self, code: FailureCode, message: str) -> Result:
        return Result(success=False, code=code, message=message)

    def check_success(self) -> Result:
        """Judge the run by the check that the manifest names. The answer can be "can't tell"."""
        return self._ask(protocol.CheckSuccess())


class World:
    """An empty table to put things on, before a simulated run."""

    def __init__(self, runtime: Runtime, seed: int) -> None:
        import random

        self._ask = runtime.ask
        self.objects: list[protocol.SceneObject] = []
        self.random = random.Random(seed)  # noqa: S311 - scenes need to be repeatable, not secret

    def place(
        self,
        description: str,
        size: float | None = None,
        at: tuple[float, float] | None = None,
        turn: float = 0,
    ) -> protocol.SceneObject:
        """Put something, such as a `red cube`, on the table. `size` is how wide it is.

        Without `at`, it goes to a random spot where this arm can work, turned at random.
        """
        from ropaca.objects import UnknownThing, parse

        try:
            thing = parse(description)
        except UnknownThing as error:
            raise Refused("object_not_found", str(error)) from None
        sides = protocol.sized(thing.shape, size or (0.035 if thing.shape == "button" else 0.025))
        fixed = protocol.Spot(x=at[0], y=at[1], turn=turn) if at else None
        spot = self._ask(protocol.FindSpot(shape=thing.shape, size=sides, at=fixed))
        placed = protocol.SceneObject(
            name=f"{thing} {len(self.objects) + 1}",
            colour=thing.colour,
            shape=thing.shape,
            position=(spot.x, spot.y, sides[2] / 2),
            size=sides,
            turn=spot.turn,
        )
        self.objects.append(placed)
        return placed

    def keep_free(self, place: tuple[float, float]) -> None:
        """Nothing that gets a random spot after this will lie within 7 cm of this place."""
        spot = protocol.Spot(x=place[0], y=place[1], turn=0)
        self._ask(protocol.FindSpot(shape="cube", size=(0.025,) * 3, at=spot))

    def give_pen(self, colour: Colour = "blue", length: float = 0.04) -> None:
        """Let the gripper hold a pen from the beginning, which sticks out this far."""
        self.objects.append(
            protocol.SceneObject(
                name=f"{colour} pen",
                colour=colour,
                shape="pen",
                position=(0, 0, 0),
                size=(0.008, 0.008, length),
            )
        )


type SkillFunction = Callable[..., Result]
type SceneFunction = Callable[..., Any]


def skill(function: SkillFunction) -> SkillFunction:
    """Marks the function that `ropaca run` calls. A `skill.py` has exactly one."""
    function._kind = "skill"  # type: ignore[attr-defined]
    return function


def scene(function: SceneFunction) -> SceneFunction:
    """Marks the function that sets the table for a simulated run. A `scene.py` has exactly one."""
    function._kind = "scene"  # type: ignore[attr-defined]
    return function
