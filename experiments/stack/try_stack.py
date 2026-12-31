"""How often does a network put the red cube on the blue one or to the left, and with which arm?

    python experiments/stack/try_stack.py stack so101 --model FOLDER --trials 50 --seed 9000000
    python experiments/stack/try_stack.py stack so101 --playback SCENES --recorded-on wx250s

`--playback` needs no network. It plays back where the hand should have been in the examples that
scenes.py has made, also those of another arm. `--save FILE` keeps a line of JSON for each run.
"""

import argparse
import json
import math
import os
import sys
import tempfile
import threading
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import redraw  # this folder's own, so before the other folders come first
import scenes

ROOT = Path(__file__).parents[2]
sys.path[:0] = [str(ROOT / "experiments/any-picture")]

import numpy as np  # noqa: E402
import try_picture  # noqa: E402

from ropaca import library, protocol  # noqa: E402
from ropaca.matcher import Trials  # noqa: E402
from ropaca.perception.standard import Memory, picture  # noqa: E402
from ropaca.protocol import SceneObject  # noqa: E402
from ropaca.runtime import run  # noqa: E402
from ropaca.sim import Simulation  # noqa: E402

import hand  # noqa: E402 # isort: skip

SECONDS, STEPS = 30, 10


def attempt(
    task: str,
    arm: str,
    seed: int,
    objects: Sequence[SceneObject],
    policy: hand.Policy,
    seconds: float,
) -> dict[str, Any]:
    """Whether it worked, and how far beside the cube and its goal the hand was when it closed and
    let go."""
    memory, way = Memory(), []

    def look(simulation: Simulation, seen: hand.Numbers) -> hand.Picture:
        if not way:

            def note() -> None:
                state = simulation.read()
                its = redraw._hand(arm).numbers(state.joints, state.gripper)
                way.append([*its, simulation.truth()[red].position[2]])

            simulation.after_tick = note
        view, state = simulation.cameras["front"].take(), simulation.read()
        return picture(view, hand.AREA, hand._arm(arm), state.joints, seen.tolist(), memory)

    red = next(thing.name for thing in objects if thing.colour == "red")
    which, params = scenes.SKILL[task], scenes.PARAMS[task]
    result = hand.attempt(
        arm, seed, objects, policy, seconds, look=look, task=which, params=params, follows=True
    )
    places = {thing.colour: thing.position for thing in objects}
    goal = scenes.THERE if task == "put" else places["blue"][:2]
    row: dict[str, Any] = {"worked": bool(result.success), "why": result.message}
    path = np.array(way)
    lifted = np.flatnonzero(path[:, -1] > places["red"][2] + 0.02)
    row["lifted"] = bool(len(lifted))
    low = path[: lifted[0]] if len(lifted) else path
    low = low[low[:, 2].argmin()]
    row["beside_red_mm"] = round(1000 * math.dist(low[:2], places["red"][:2]), 1)
    if len(lifted):
        carried = path[lifted[0] :]
        opens = np.flatnonzero(carried[:, 5] > carried[:10, 5].mean() + 0.1)
        there = carried[opens[0]] if len(opens) else carried[-1]
        row["beside_goal_mm"] = round(1000 * math.dist(there[:2], goal), 1)
        row["let_go"] = bool(len(opens))
    return row


def laid_out(task: str, arm: str, seed: int) -> tuple[protocol.SceneObject, ...]:
    folder, skill = library.skill(scenes.SKILL[task])
    robot = library.arm(arm)
    return run.lay_out(robot, folder, skill, scenes.PARAMS[task], [seed], threading.Event())[0]


def recorded(file: Path) -> tuple[list[SceneObject], hand.Policy, float]:
    scene, arm = np.load(file), file.stem.rpartition("-")[0]
    objects = [SceneObject.model_validate_json(thing) for thing in scene["objects"]]
    then = scene["then"]
    simulation = hand.on_stage(hand._arm(arm), objects)
    simulation.connect()
    grip = []
    for qpos in scene["qpos"]:
        simulation.data.qpos[:] = qpos
        grip.append(simulation.read().gripper)
    simulation.disconnect()
    left = redraw.answers(arm, then, grip).tolist()
    seconds = len(left) / hand.RATE

    def policy(seen: hand.Numbers, image: hand.Picture) -> Sequence[Sequence[float]]:
        now, left[:] = left[:STEPS], left[STEPS:] or left[-1:]
        return now

    return objects, policy, seconds


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("task", choices=scenes.SKILL)
    parser.add_argument("arm")
    which = parser.add_mutually_exclusive_group(required=True)
    which.add_argument("--model", help="the folder `pretrained_model` of a checkpoint")
    which.add_argument("--playback", type=Path, metavar="SCENES")
    parser.add_argument("--recorded-on", metavar="ARM")
    parser.add_argument("--trials", type=int, default=50)
    parser.add_argument("--seed", type=int, default=9_000_000)
    parser.add_argument("--save", type=Path)
    asked = parser.parse_args()
    pace = min(1.0, library.arm(asked.arm).profile.limits.max_tool_speed_mps / 0.5)
    rows = []
    with tempfile.TemporaryDirectory() as home:
        os.environ["ROPACA_HOME"] = home
        if asked.playback:
            files = sorted(asked.playback.glob(f"{asked.recorded_on or asked.arm}-*.npz"))
            jobs = [(int(file.stem[-7:]), *recorded(file)) for file in files[: asked.trials]]
        else:
            model, seeds = try_picture.network(asked.model, None), range(asked.trials)
            jobs = [
                (asked.seed + n, laid_out(asked.task, asked.arm, asked.seed + n), model, SECONDS)
                for n in seeds
            ]
        for seed, objects, policy, seconds in jobs:
            row = {"arm": asked.arm, "seed": seed}
            row |= attempt(asked.task, asked.arm, seed, objects, policy, seconds / pace)
            rows.append(row)
            print(json.dumps(row), flush=True)
            if asked.save:
                with asked.save.open("a") as file:
                    print(json.dumps(row), file=file)
    print(f"{asked.arm}: {Trials(sum(row['worked'] for row in rows), len(rows))}, simulated")


if __name__ == "__main__":
    main()
