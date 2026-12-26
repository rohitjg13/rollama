"""What a skill author uses.

    from rollama.sdk import Context, Result, skill

    @skill
    def pick_cube(ctx: Context, object: str, speed: float) -> Result:
        ...

Positions are in metres, in the base frame: the origin is on the table under the arm's first axis,
+x points forward, +y left and +z up. Speeds go from 0 to 1, where 1 is as fast as this arm is
allowed.
"""

from collections.abc import Callable
from typing import Any, Protocol

import numpy as np
from numpy.typing import NDArray

from rollama import protocol
from rollama.protocol import Grasp, Pose, Refused, Result, RobotFacts, Target
from rollama.schemas.skill import FailureCode

# What a manifest's `sdk` range is compared with. A change that breaks skills raises the second
# number until 1.0, and the first one after that.
VERSION = "0.1.0"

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


def _pose(target: Pose | Grasp) -> Pose:
    return target.pose if isinstance(target, Grasp) else target


class Arm:
    def __init__(self, runtime: Runtime) -> None:
        self._ask = runtime.ask

    @property
    def pose(self) -> Pose:
        """Where the tool is now."""
        return self._ask(protocol.WhereIsTool())

    def can_reach(self, target: Pose | Grasp) -> bool:
        """For a grasp, the arm must also be able to come down on it from above."""
        above = protocol.HOVER if isinstance(target, Grasp) else 0
        return self._ask(protocol.CanReach(pose=_pose(target), above=above))

    def move_to(self, target: Pose | Grasp, speed: float = 0.5) -> None:
        """Go there. The arm goes straight to a grasp, so that it doesn't knock the object over."""
        straight = isinstance(target, Grasp)
        self._ask(protocol.Move(pose=_pose(target), speed=speed, straight=straight))

    def move_line(self, target: Pose | Grasp, speed: float = 0.5) -> None:
        """Go there in a straight line."""
        self._ask(protocol.Move(pose=_pose(target), speed=speed, straight=True))

    def move_above(
        self, target: Pose | Grasp, speed: float = 0.5, height: float = protocol.HOVER
    ) -> None:
        """Go to a point above it. The gripper may tilt here if that helps the arm reach."""
        self._ask(protocol.Move(pose=_pose(target), above=height, speed=speed))

    def lift(self, height: float, speed: float = 0.5) -> None:
        """Go straight up. The gripper may tilt on the way if the arm can't avoid it."""
        x, y, z = self.pose.position
        self.move_line(Pose(position=(x, y, z + height)), speed)

    def home(self, speed: float = 0.5) -> None:
        self._ask(protocol.GoHome(speed=speed))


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

    def place(self, description: str, size: float = 0.025) -> protocol.SceneObject:
        """Put something, such as a `red cube`, at a random spot that this arm can work at."""
        from rollama.objects import BLOCK_LENGTH, UnknownThing, parse

        try:
            thing = parse(description)
        except UnknownThing as error:
            raise Refused("object_not_found", str(error)) from None
        length = size * BLOCK_LENGTH if thing.shape == "block" else size
        spot = self._ask(protocol.FindSpot(size=(length, size, size)))
        placed = protocol.SceneObject(
            name=f"{thing} {len(self.objects) + 1}",
            colour=thing.colour,
            shape=thing.shape,
            position=(spot.x, spot.y, size / 2),
            size=(length, size, size),
            turn=spot.turn,
        )
        self.objects.append(placed)
        return placed


type SkillFunction = Callable[..., Result]
type SceneFunction = Callable[..., Any]


def skill(function: SkillFunction) -> SkillFunction:
    """Marks the function that `rollama run` calls. A `skill.py` has exactly one."""
    function._kind = "skill"  # type: ignore[attr-defined]
    return function


def scene(function: SceneFunction) -> SceneFunction:
    """Marks the function that sets the table for a simulated run. A `scene.py` has exactly one."""
    function._kind = "scene"  # type: ignore[attr-defined]
    return function
