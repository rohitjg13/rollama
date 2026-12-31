"""One simulated arm as a network sees it that knows no joints: a picture, and six numbers.

The numbers are the same for every arm. ropaca turns them into joint angles, and the safety layer
checks these as always. That part is `ropaca.runtime.hand`.
"""

import functools
import threading
from collections.abc import Callable, Sequence

import numpy as np
from numpy.typing import NDArray

from ropaca import library
from ropaca.adapter import ByHand
from ropaca.protocol import ParamValue, Refused, Result, SceneObject
from ropaca.robot import Robot
from ropaca.runtime.controller import Controller
from ropaca.runtime.hand import Hand as Hand  # the other files take it from here
from ropaca.runtime.run import SETTLING, planner_for
from ropaca.runtime.session import Session
from ropaca.safety import SafetyLayer, SafetyStop
from ropaca.schemas.skill import HAND
from ropaca.sim import Simulation, scene
from ropaca.types import ignore

NAMES = HAND

SKILL = "pick-cube"
PARAMS: dict[str, ParamValue] = {"object": "red cube", "speed": 0.5}
RATE = 10  # actions a second
# All arms get the camera and the table that this one has.
AREA = scene.workspace(library.arm("so101"))

type Numbers = NDArray[np.float32]
type Picture = NDArray[np.uint8]
type Policy = Callable[[Numbers, Picture], Sequence[Sequence[float]]]
type Look = Callable[[Simulation, Numbers], Picture]


@functools.cache
def _arm(name: str) -> Robot:
    return library.arm(name)


def on_stage(robot: Robot, objects: Sequence[SceneObject] = (), *, seed: int = 0) -> Simulation:
    """A simulation in which every arm has the same table and the same camera."""
    return Simulation(robot, objects, seed=seed, area=AREA)


def shrunk(image: Picture) -> Picture:
    """Half as wide and high, as in the examples."""
    height, width, _ = image.shape
    blocks = image.reshape(height // 2, 2, width // 2, 2, 3)
    halved: Picture = blocks.mean(axis=(1, 3)).round().astype(np.uint8)
    return halved


def attempt(
    arm: str,
    seed: int,
    objects: Sequence[SceneObject],
    policy: Policy,
    seconds: float,
    say: Callable[[str], None] = ignore,
    look: Look | None = None,
    *,
    task: str = SKILL,
    params: dict[str, ParamValue] = PARAMS,
    follows: bool = False,
) -> Result:
    """Let a policy move this arm for so long, and judge it as `ropaca test` would judge a `task`.
    `look` makes its pictures, if they aren't just those of the camera."""
    look = look or (lambda simulation, seen: shrunk(simulation.cameras["front"].take().image))
    robot, (_, skill) = _arm(arm), library.skill(task)
    adapter = ByHand(robot, RATE, 1, follows=follows)
    simulation = on_stage(robot, objects, seed=seed)
    safety = SafetyLayer(simulation, robot, on_event=say)
    try:
        safety.connect()
        safety.enable()
        with Controller(
            safety,
            live=False,
            limit=seconds + 5,
            stop=threading.Event(),
            on_tick=lambda state, sent: None,
        ) as controller:
            session = Session(
                planner_for(robot, skill),
                controller,
                simulation.cameras,
                skill,
                params,
                speed=1,
                share=lambda image: (),
                say=say,
                simulation=simulation,
            )
            controller.wait(SETTLING)
            end = controller.state.time + seconds
            while controller.state.time < end:
                seen = np.array(adapter.state(controller.state), np.float32)
                adapter.steer(controller, policy(seen, look(simulation, seen)))
            hold = controller.sent
            rest = controller.state.time + 1
            controller.steer(lambda sent: hold, lambda: controller.state.time < rest)
            if adapter.too_fast:
                say(f"{adapter.too_fast} actions were too fast for this arm.")
            return session.verdict()
    except (SafetyStop, Refused) as error:
        return Result(success=False, code=error.code, message=str(error))
    finally:
        safety.disconnect()
