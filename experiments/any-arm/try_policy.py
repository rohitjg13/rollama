"""How often does a policy that knows no joints pick up the red cube with this arm?

    python experiments/any-arm/try_policy.py gen3lite --model FOLDER --trials 40 --seed 2000000
    python experiments/any-arm/try_policy.py gen3lite --recorded-on gen3lite --seed 2500000

The second one needs no training: it plays back where the hand of an arm should have been in an
example, through the same code. If that doesn't work, no network can.
"""

import argparse
import math
import os
import tempfile
import threading
from collections.abc import Iterable, Sequence
from concurrent.futures import ProcessPoolExecutor
from functools import partial

import hand
import make_examples
import numpy as np

from ropaca import library, protocol
from ropaca.runtime import run

SECONDS = 20  # that the network moves the arm. Only 1 in 100 examples takes longer
STEPS = 10  # how many actions the arm does before it looks again, as in the training


def scene(arm: str, seed: int) -> tuple[protocol.SceneObject, ...]:
    """What `ropaca test pick-cube` would put on the table for this arm."""
    folder, skill = library.skill(hand.SKILL)
    robot = library.arm(arm)
    return run.lay_out(robot, folder, skill, hand.PARAMS, [seed], threading.Event())[0]


def attempt(
    arm: str, objects: Sequence[protocol.SceneObject], policy: hand.Policy, seed: int, wrong: float
) -> tuple[bool, str]:
    """Whether it worked, and what to know about it. All places are `wrong` by so many metres."""
    way: list[hand.Numbers] = []
    said: list[str] = []
    off = np.zeros(len(hand.NAMES))
    angle = np.random.default_rng(seed).uniform(0, math.tau)
    off[:2] = wrong * math.cos(angle), wrong * math.sin(angle)

    def watched(seen: hand.Numbers, image: hand.Picture) -> list[list[float]]:
        way.append(seen)
        return [(np.array(action) + off).tolist() for action in policy(seen, image)]

    result = hand.attempt(arm, seed, objects, watched, SECONDS, said.append)
    red = next(thing for thing in objects if thing.colour == "red").position
    low = min(way, key=lambda seen: float(seen[2]))
    away = 1000 * math.dist(low[:2], red[:2])
    return bool(result.success), (
        f"{result.message} When lowest, the hand was {away:.0f} mm beside the cube and "
        f"{1000 * low[2]:.0f} mm high. {' '.join(said[:-1])}"
    )


def play_back(arm: str, recorded_on: str, wrong: float, seed: int) -> tuple[bool, str] | None:
    episode = make_examples.example(recorded_on, seed)
    if episode is None:
        return None
    left = [action.tolist() for action in episode.actions]

    def recorded(seen: hand.Numbers, image: hand.Picture) -> list[list[float]]:
        now, left[:] = left[:STEPS], left[STEPS:] or left[-1:]
        return now

    return attempt(arm, scene(recorded_on, seed), recorded, seed, wrong)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("arm")
    which = parser.add_mutually_exclusive_group(required=True)
    which.add_argument("--model", help="the folder `pretrained_model` of a checkpoint")
    which.add_argument("--recorded-on", metavar="ARM")
    parser.add_argument("--trials", type=int, default=20)
    parser.add_argument("--seed", type=int, required=True)
    parser.add_argument("--wrong-mm", type=float, default=0, help="move all places aside by this")
    parser.add_argument("--device")
    parser.add_argument("--jobs", type=int, default=2, help="for --recorded-on")
    asked = parser.parse_args()

    worked, tried, seeds = 0, 0, range(asked.seed, asked.seed + 2 * asked.trials)
    ends: Iterable[tuple[bool, str] | None]
    with tempfile.TemporaryDirectory() as home, ProcessPoolExecutor(asked.jobs) as pool:
        os.environ["ROPACA_HOME"] = home
        wrong = asked.wrong_mm / 1000
        if asked.model:
            from ropaca.worker import policy

            model, ready = policy.load(
                protocol.LoadPolicy(
                    folder=asked.model,
                    images={"front": "observation.images.front"},
                    state=len(hand.NAMES),
                    action=len(hand.NAMES),
                    device=asked.device,
                )
            )
            print(f"It thinks for {max(ready.seconds):.2f} s on {ready.device}.")

            def network(seen: hand.Numbers, image: hand.Picture) -> Sequence[Sequence[float]]:
                return model(tuple(seen.tolist()), {"front": image})

            ends = (attempt(asked.arm, scene(asked.arm, s), network, s, wrong) for s in seeds)
        else:
            ends = pool.map(partial(play_back, asked.arm, asked.recorded_on, wrong), seeds)
        for seed, end in zip(seeds, ends, strict=False):
            if end is None:
                print(f"{seed}: there is no example, as `pick-cube` failed")
                continue
            tried, worked = tried + 1, worked + end[0]
            print(f"{seed}: {'worked' if end[0] else 'FAILED'}. {end[1]}", flush=True)
            if tried == asked.trials:
                pool.shutdown(cancel_futures=True)
                break
    print(f"{asked.arm}: {worked} of {tried} worked")


if __name__ == "__main__":
    main()
