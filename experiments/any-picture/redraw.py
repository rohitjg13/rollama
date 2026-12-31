"""Draws the examples again, from how the arm and all things stood in them. Nothing is simulated.

    python experiments/any-picture/redraw.py FROM TO

FROM is what examples.py has made. Two things are different in TO. What the arm hides is shown as it
was last seen. And in the last centimetres before the hand closes, it is often a little beside its
way and turned a little wrongly, while the answers stay the right ones. So a network can learn there
how to get back. This needs LeRobot, as in any-arm.
"""

import argparse
import math
import shutil
from multiprocessing import get_context
from pathlib import Path

import examples  # first, because it says where the other experiments are
import mujoco
import numpy as np
from numpy.typing import NDArray

from ropaca.perception.standard import Memory
from ropaca.protocol import SceneObject
from ropaca.sim import Simulation
from ropaca.types import Array

import hand  # isort: skip
import make_examples as any_arm  # isort: skip

BESIDE, TURNED = 0.025, math.radians(15)  # at most: metres, and radians
RIGHT = 1 / 4  # of the time there is no mistake
APART = 4  # pictures from one mistake to the next. Between them, it changes evenly
FROM, FULLY = 0.07, 0.05  # metres above the table: where mistakes begin, and are at their full size
SETTLED = 2  # pictures. For so long before the hand begins to close, there are no more mistakes


def mistakes(states: Array, actions: Array, chance: np.random.Generator) -> Array:
    """For each picture, how far the hand is beside its way, in x and y, and how wrongly turned."""
    count = len(states)
    opened = int(np.argmax(states[:, -1] > 0.95))
    shut = opened + int(np.argmax(actions[opened:, -1] < 0.95))
    knots = np.arange(0, count + APART, APART)
    size, way, turned = chance.uniform((0, 0, -1), 1, (len(knots), 3)).T
    way *= math.tau
    each = [BESIDE * size * np.cos(way), BESIDE * size * np.sin(way), TURNED * turned]
    each = [np.where(chance.uniform(size=len(knots)) < RIGHT, 0, part) for part in each]
    off = np.column_stack([np.interp(np.arange(count), knots, part) for part in each])
    off *= np.clip((FROM - states[:, 2]) / (FROM - FULLY), 0, 1)[:, None]
    off[:opened] = off[max(shut - SETTLED + 1, 0) :] = 0
    return off


def misplace(arm: str, simulation: Simulation, off: Array) -> None:
    """Put the hand so far beside where it is. It doesn't get as far as anything on the table."""
    state = simulation.read()
    x, y, z, c, s, gripper = map(float, examples._hand(arm).numbers(state.joints, state.gripper))
    for part in (1, 0.5, 0.25, 0):
        joints, turn = state.joints, math.atan2(s, c) + 4 * part * off[2]
        there = (x + part * off[0], y + part * off[1], z, math.cos(turn), math.sin(turn), gripper)
        for _ in range(3 if part else 0):
            joints = examples._hand(arm).joints(there, joints)
        for number, place in enumerate(hand._arm(arm).qpos(joints, state.gripper)):
            name = hand._arm(arm).model.joint(number).name
            simulation.data.joint(name).qpos = place
        mujoco.mj_forward(simulation.model, simulation.data)
        if not simulation.touching():
            return


def drawn(
    job: tuple[Path, NDArray[np.float32], NDArray[np.float32]], moved: bool = True
) -> tuple[NDArray[np.uint8], NDArray[np.float32]]:
    """The pictures, and where the hand is in them. If the moved camera sees too little of the
    table, they come from the usual place."""
    file, states, actions = job
    scene, (arm, _, seed) = np.load(file), file.stem.rpartition("-")
    objects = [SceneObject.model_validate_json(thing) for thing in scene["objects"]]
    simulation = hand.on_stage(hand._arm(arm), objects, seed=int(seed))
    simulation.connect()
    if moved:
        examples.somewhere(simulation, int(seed))
    memory, pictures, numbers = Memory(), [], []
    try:
        chance = np.random.default_rng([int(seed), 3])
        for qpos, off in zip(scene["qpos"], mistakes(states, actions, chance), strict=True):
            simulation.data.qpos[:] = qpos
            mujoco.mj_forward(simulation.model, simulation.data)
            if off.any():
                misplace(arm, simulation, off)
            view, state = simulation.cameras["front"].take(), simulation.read()
            pictures.append(examples.seen(arm, simulation, view, memory))
            numbers.append(examples._hand(arm).numbers(state.joints, state.gripper))
    except OSError:
        if not moved:
            raise
        return drawn(job, moved=False)
    finally:
        simulation.disconnect()
    return np.array(pictures), np.array(numbers, np.float32)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("old", type=Path)
    parser.add_argument("new", type=Path)
    parser.add_argument("--jobs", type=int, default=1)
    asked = parser.parse_args()

    from lerobot.datasets.lerobot_dataset import LeRobotDataset

    old = LeRobotDataset("local/x", root=asked.old, video_backend="pyav")
    table = old.hf_dataset.with_format("numpy")
    states, actions = (np.stack(table[name]) for name in ("observation.state", "action"))
    ends = np.flatnonzero(np.diff(np.stack(table["episode_index"]))) + 1
    files = sorted((asked.old / "scenes").glob("*.npz"), key=lambda file: int(file.stem[-7:]))
    ways = np.split(states, ends), np.split(actions, ends)
    dataset = any_arm.created(asked.new)
    (asked.new / "scenes").mkdir()
    # MuJoCo's pictures leave something behind in the memory, so each process only makes a few. With
    # `max_tasks_per_child`, ProcessPoolExecutor stands still once all of them have made theirs.
    with get_context("spawn").Pool(asked.jobs, maxtasksperchild=20) as pool:
        done = pool.imap(drawn, zip(files, *ways, strict=True))
        for number, (file, now, episode) in enumerate(zip(files, ways[1], done, strict=True), 1):
            any_arm.add(dataset, *episode, now)
            shutil.copy(file, asked.new / "scenes")
            if number % 10 == 0:
                print(f"{number} of {len(files)} examples", flush=True)
    dataset.finalize()


if __name__ == "__main__":
    main()
