"""Makes the pictures for stacking, from how the arm and all things stood. Nothing is simulated.

    python experiments/stack/redraw.py stack SCENES TO

SCENES is what scenes.py has made. As in any-picture/redraw.py, the hand is often a little beside
its way and turned a little wrongly, and what it holds with it, while the answers stay the right
ones. What the arm hides is shown as it was last seen. This needs LeRobot, as in any-arm.
"""

import argparse
import functools
import math
import sys
from collections.abc import Sequence
from multiprocessing import get_context
from pathlib import Path

ROOT = Path(__file__).parents[2]
sys.path[:0] = [str(ROOT / "experiments/any-picture")]

import examples  # noqa: E402 - first, because it says where the other experiments are
import mujoco  # noqa: E402
import numpy as np  # noqa: E402
from numpy.typing import NDArray  # noqa: E402

from ropaca import frames  # noqa: E402
from ropaca.perception.standard import Memory, picture  # noqa: E402
from ropaca.protocol import SceneObject  # noqa: E402
from ropaca.runtime.hand import Hand  # noqa: E402
from ropaca.sim import Simulation  # noqa: E402
from ropaca.types import Array  # noqa: E402

import hand  # noqa: E402 # isort: skip
import make_examples as any_arm  # noqa: E402 # isort: skip

BESIDE, TURNED = 0.025, math.radians(15)  # at most: metres, and radians
RIGHT = 1 / 4  # of the time there is no mistake
APART = 4  # pictures from one mistake to the next. Between them, it changes evenly
SETTLED = 2  # pictures without one before the hand closes, and before it lets go
CARRIED = 3  # pictures after it holds something, until there are mistakes again
OPEN, FREE = 0.95, 0.05  # of the opening. Something is let go once it opens by `FREE`
TASK = {"stack": "Put the red cube on the blue cube", "put": "Put the red cube to the left"}


@functools.cache
def _hand(arm: str) -> Hand:
    return Hand(hand._arm(arm), follows=True)


def phases(grip: Array) -> tuple[int, int, int, int]:
    """When the hand is open, when it begins to close, when it holds something, and when it begins
    to let go."""
    opened = int(np.argmax(grip > OPEN))
    shut = opened + int(np.argmax(grip[opened:] < OPEN))
    held = float(np.median(grip[shut + 10 : shut + 30]))
    holds = shut + int(np.argmax(grip[shut:] < held + FREE / 2)) + 1
    free = holds + int(np.argmax(grip[holds:] > held + FREE))
    return opened, shut, holds, free


def mistakes(grip: Array, chance: np.random.Generator) -> Array:
    """For each picture, how far the hand is beside its way, in x and y, and how wrongly turned."""
    count, (opened, shut, holds, free) = len(grip), phases(grip)
    knots = np.arange(0, count + APART, APART)
    size, way, turned = chance.uniform((0, 0, -1), 1, (len(knots), 3)).T
    way *= math.tau
    each = [BESIDE * size * np.cos(way), BESIDE * size * np.sin(way), TURNED * turned]
    each = [np.where(chance.uniform(size=len(knots)) < RIGHT, 0, part) for part in each]
    off = np.column_stack([np.interp(np.arange(count), knots, part) for part in each])
    off[:opened] = off[shut - SETTLED + 1 : holds + CARRIED] = off[free - SETTLED + 1 :] = 0
    return off


def misplace(arm: str, simulation: Simulation, off: Array, held: str | None) -> None:
    """Put the hand so far beside where it is, with what it holds. It doesn't get as far as anything
    on the table."""
    state, its = simulation.read(), _hand(arm)
    x, y, z, c, s, gripper = map(float, its.numbers(state.joints, state.gripper))
    before, placed = its._kinematics.tool(state.joints), simulation.data.qpos.copy()
    for part in (1, 0.5, 0.25):
        turn = math.atan2(s, c) + 4 * part * off[2]
        there = (x + part * off[0], y + part * off[1], z, math.cos(turn), math.sin(turn), gripper)
        joints = state.joints
        for _ in range(3):
            joints = its.joints(there, joints)
        for number, place in enumerate(hand._arm(arm).qpos(joints, state.gripper)):
            name = hand._arm(arm).model.joint(number).name
            simulation.data.joint(name).qpos = place
        if held:
            after = its._kinematics.tool(joints)
            was, now = frames.matrix(before.rotation), frames.matrix(after.rotation)
            body = simulation.model.body(f"object/{held}")
            free = simulation.model.jnt_qposadr[body.jntadr[0]]
            spot, lies = placed[free : free + 3], placed[free + 3 : free + 7]
            moved = now @ was.T
            simulation.data.qpos[free : free + 3] = after.position + moved @ (
                spot - before.position
            )
            simulation.data.qpos[free + 3 : free + 7] = frames.quaternion(
                moved @ frames.matrix(lies)
            )
        mujoco.mj_forward(simulation.model, simulation.data)
        if not set(simulation.touching()) - {held}:
            return
        simulation.data.qpos[:] = placed
    mujoco.mj_forward(simulation.model, simulation.data)


def answers(arm: str, then: Array, grip: Sequence[float]) -> NDArray[np.float32]:
    """Where the hand should be next. `then` has the joints for that, and `grip` how far open it is
    in each picture, which moves the place on some arms."""
    later = [*grip[1:], grip[-1]]
    rows = zip(then.astype(float), later, strict=True)
    places = [[*_hand(arm).numbers(row[:-1], wide)[:-1], row[-1]] for row, wide in rows]
    return np.array(places, np.float32)


def drawn(
    file: Path, moved: bool = True
) -> tuple[NDArray[np.uint8], NDArray[np.float32], NDArray[np.float32]]:
    """The pictures, where the hand is in them, and where it should be next. If the moved camera
    sees too little of the table, they come from the usual place."""
    scene, (arm, _, seed) = np.load(file), file.stem.rpartition("-")
    objects = [SceneObject.model_validate_json(thing) for thing in scene["objects"]]
    red = next(thing.name for thing in objects if thing.colour == "red")
    simulation = hand.on_stage(hand._arm(arm), objects, seed=int(seed))
    simulation.connect()
    if moved:
        examples.somewhere(simulation, int(seed))
    its, memory, pictures, numbers = _hand(arm), Memory(), [], []
    try:
        grip = []
        for qpos in scene["qpos"]:
            simulation.data.qpos[:] = qpos
            grip.append(simulation.read().gripper)
        _, _, holds, free = phases(np.array(grip))
        chance = np.random.default_rng([int(seed), 3])
        for number, (qpos, off) in enumerate(
            zip(scene["qpos"], mistakes(np.array(grip), chance), strict=True)
        ):
            simulation.data.qpos[:] = qpos
            mujoco.mj_forward(simulation.model, simulation.data)
            if off.any():
                misplace(arm, simulation, off, red if holds <= number < free else None)
            view, state = simulation.cameras["front"].take(), simulation.read()
            now = its.numbers(state.joints, state.gripper)
            pictures.append(picture(view, hand.AREA, hand._arm(arm), state.joints, now, memory))
            numbers.append(now)
    except OSError:
        if not moved:
            raise
        return drawn(file, moved=False)
    finally:
        simulation.disconnect()
    return np.array(pictures), np.array(numbers, np.float32), answers(arm, scene["then"], grip)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("task", choices=TASK)
    parser.add_argument("scenes", type=Path)
    parser.add_argument("new", type=Path)
    parser.add_argument("--jobs", type=int, default=4)
    asked = parser.parse_args()
    any_arm.one_arm.TASK = TASK[asked.task]
    files = sorted(asked.scenes.glob("*.npz"), key=lambda file: int(file.stem[-7:]))
    dataset = any_arm.created(asked.new)
    # MuJoCo's pictures leave something behind in the memory, so each process only makes a few.
    with get_context("spawn").Pool(asked.jobs, maxtasksperchild=20) as pool:
        for number, episode in enumerate(pool.imap(drawn, files), 1):
            any_arm.add(dataset, *episode)
            if number % 10 == 0:
                print(f"{number} of {len(files)} examples", flush=True)
    dataset.finalize()


if __name__ == "__main__":
    main()
