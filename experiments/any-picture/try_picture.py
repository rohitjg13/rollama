"""How often does the network pick up the red cube, with which arm, and with the camera where?

    python experiments/any-picture/try_picture.py so101 --model FOLDER --trials 40 --seed 2000000
    python experiments/any-picture/try_picture.py gen3lite --model FOLDER --trials 100 \\
        --seed 3000000 --far 0.3 --turned 5
    python experiments/any-picture/try_picture.py gen3lite --playback --trials 10 --seed 2500000

`--far` is how many metres the camera has moved, and `--turned` how many degrees it is turned at
most. `--save FILE` keeps a line of JSON for each run, and goes on where it was interrupted.
`--playback` needs no network: it plays back where the hand should have been in an example.
"""

import argparse
import itertools
import json
import math
import os
import tempfile
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import examples  # first, because it says where the other experiments are
import numpy as np

from ropaca import protocol
from ropaca.adapter import USUAL
from ropaca.matcher import Trials
from ropaca.perception.standard import Memory
from ropaca.sim import Simulation

import hand  # isort: skip
import try_policy as any_arm  # isort: skip

LEARNT = ("so101", "rx200", "wx250s", "panda")
FINAL = 3_000_000  # the first seed of the one test at the end


def attempt(
    arm: str, seed: int, policy: hand.Policy, far: float, turned: float, remember: bool = False
) -> dict[str, Any]:
    """Whether it worked, and how far beside the cube the open hand was at its lowest."""
    objects, way = any_arm.scene(arm, seed), []
    memory = Memory() if remember else None

    def look(simulation: Simulation, seen: hand.Numbers) -> hand.Picture:
        if not way:
            chance = np.random.default_rng([seed, 2])
            examples.put(simulation, chance, far, chance.uniform(0, turned))
            ticks = itertools.count()

            def note() -> None:
                if next(ticks) % 5 == 0:
                    state = simulation.read()
                    way.append(examples._hand(arm).numbers(state.joints, state.gripper))

            way.append(seen)
            simulation.after_tick = note
        return examples.seen(arm, simulation, simulation.cameras["front"].take(), memory)

    said: list[str] = []
    # As in ropaca, an arm that has to move more slowly gets more time.
    seconds = any_arm.SECONDS / min(1, hand._arm(arm).profile.limits.max_tool_speed_mps / USUAL)
    result = hand.attempt(arm, seed, objects, policy, seconds, said.append, look)
    red = next(thing for thing in objects if thing.colour == "red").position
    places = np.array(way)
    opened = int(np.argmax(places[:, -1] > 0.9 * places[:, -1].max()))
    low = places[opened:][places[opened:, 2].argmin()]
    return {
        "worked": bool(result.success),
        "beside_mm": round(1000 * math.dist(low[:2], red[:2]), 1),
        "height_mm": round(1000 * float(low[2]), 1),
        "too_fast": sum("too fast" in text for text in said),
    }


def played_back(arm: str, seed: int) -> hand.Policy | None:
    """Knows what to do from an example, and never looks. None if there is no example."""
    episode = any_arm.make_examples.example(arm, seed)
    if episode is None:
        return None
    left = [action.tolist() for action in episode.actions]

    def policy(seen: hand.Numbers, image: hand.Picture) -> Sequence[Sequence[float]]:
        now, left[:] = left[: any_arm.STEPS], left[any_arm.STEPS :] or left[-1:]
        return now

    return policy


def network(folder: str, device: str | None) -> hand.Policy:
    import torch

    from ropaca.worker import policy

    torch.set_num_threads(2)  # something else may be learning on this computer
    numbers, images = len(hand.NAMES), {"front": "observation.images.front"}
    job = protocol.LoadPolicy(
        folder=folder, images=images, state=numbers, action=numbers, device=device
    )
    model, ready = policy.load(job)
    print(f"It thinks for {max(ready.seconds):.2f} s on {ready.device}.")
    return lambda seen, image: model(tuple(seen.tolist()), {"front": image})


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("arm")
    which = parser.add_mutually_exclusive_group(required=True)
    which.add_argument("--model", help="the folder `pretrained_model` of a checkpoint")
    which.add_argument("--playback", action="store_true")
    parser.add_argument("--trials", type=int, default=40)
    parser.add_argument("--seed", type=int, required=True)
    parser.add_argument("--far", type=float, default=0)
    parser.add_argument("--turned", type=float, default=0)
    parser.add_argument("--device")
    parser.add_argument("--remember", action="store_true", help="for a network that learned so")
    parser.add_argument("--save", type=Path)
    asked = parser.parse_args()
    if asked.model and asked.arm not in LEARNT and asked.seed < FINAL:
        parser.error(f"{asked.arm} is held out. It has one test, with seeds from {FINAL} on.")

    case = {
        "model": Path(asked.model).parent.name if asked.model else "playback",
        "arm": asked.arm,
        "far": asked.far,
        "turned": asked.turned,
        **({"remembers": True} if asked.remember else {}),
    }
    kept = asked.save.read_text().splitlines() if asked.save and asked.save.exists() else []
    done = {row["seed"]: row for row in map(json.loads, kept) if row.items() >= case.items()}
    model = network(asked.model, asked.device) if asked.model else None
    seed, runs = asked.seed, []
    with tempfile.TemporaryDirectory() as home:
        os.environ["ROPACA_HOME"] = home
        while len(runs) < asked.trials:
            row = done.get(seed)
            policy = None if row else model or played_back(asked.arm, seed)
            if policy:
                row = {**case, "seed": seed}
                row |= attempt(asked.arm, seed, policy, asked.far, asked.turned, asked.remember)
                if asked.save:
                    with asked.save.open("a") as file:
                        print(json.dumps(row), file=file)
            if row:
                runs.append(row)
                result = "worked" if row["worked"] else "FAILED"
                print(f"{seed}: {result}, {row['beside_mm']:.0f} mm beside the cube", flush=True)
            else:
                print(f"{seed}: there is no example, as `pick-cube` failed")
            seed += 1
    where = f"camera moved by {100 * asked.far:g} cm and turned by up to {asked.turned:g} degrees"
    worked = Trials(sum(row["worked"] for row in runs), len(runs))
    middle, most = np.quantile([row["beside_mm"] for row in runs], (0.5, 0.9))
    print(
        f"{case['model']}, {asked.arm}, {where}: {worked}, {middle:.0f} mm beside the cube "
        f"(9 of 10: {most:.0f}), simulated"
    )


if __name__ == "__main__":
    main()
