"""Makes the examples: those of any-arm, with the picture that hides the arm, and with the camera in
another place in each of them.

    python experiments/any-picture/examples.py FOLDER --arms so101 rx200 wx250s panda

This needs LeRobot, as in any-arm.
"""

import functools
import sys
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

import numpy as np

from ropaca.perception.standard import Memory, picture
from ropaca.sim import Simulation
from ropaca.types import View

sys.path[:0] = [str(Path(__file__).parents[1] / name) for name in ("any-arm", "any-camera")]

import hand  # noqa: E402
import make_examples as any_arm  # noqa: E402
import stand  # noqa: E402

FURTHEST, MOST = 0.30, 5.0  # metres and degrees
AS_USUAL = 1 / 3  # of the examples


def put(simulation: Simulation, chance: np.random.Generator, far: float, turned: float) -> None:
    """Move the camera so many metres in some direction, aimed at the same point of the table. Then
    turn it by so many degrees about some axis."""
    way, axis = chance.normal(size=(2, 3))
    stand.put(simulation, far * way / np.linalg.norm(way), stand.rotation(axis, turned))


def somewhere(simulation: Simulation, seed: int) -> None:
    """Where the camera stands in the example with this seed."""
    chance = np.random.default_rng([seed, 1])  # so that it has nothing to do with the scene
    if chance.uniform() > AS_USUAL:
        put(simulation, chance, chance.uniform(0, FURTHEST), chance.uniform(0, MOST))


def seen(
    arm: str, simulation: Simulation, view: View, memory: Memory | None = None
) -> hand.Picture:
    """What the network gets to see of this, with the arm as it stands now."""
    state = simulation.read()
    numbers = _hand(arm).numbers(state.joints, state.gripper)
    return picture(view, hand.AREA, hand._arm(arm), state.joints, numbers, memory)


@functools.cache
def _hand(arm: str) -> hand.Hand:
    return hand.Hand(hand._arm(arm))


def example(arm: str, seed: int) -> any_arm.Example | None:
    """None if `pick-cube` failed."""

    def camera_of(simulation: Simulation) -> Callable[[], View]:
        somewhere(simulation, seed)
        take = simulation.cameras["front"].take

        def changed() -> View:
            view = take()
            image = seen(arm, simulation, view)
            # What makes the examples halves it again.
            return replace(view, image=image.repeat(2, axis=0).repeat(2, axis=1))

        return changed

    return any_arm.example(arm, seed, camera_of)


if __name__ == "__main__":
    any_arm.main(example)
