"""Lets `stack-cubes` put the red cube on the blue one, or `put-red-cube` to the left, and writes
down how the arm and all things stood, ten times a second. No pictures: redraw.py makes them.

    python experiments/stack/scenes.py stack FOLDER --arms so101 rx200 wx250s panda --episodes 150

The seeds begin at 5,000,000 for `stack` and at 5,500,000 for `put`, and every arm has its own.
Nobody ever tests with one of these.
"""

import argparse
import contextlib
import os
import sys
import tempfile
from collections.abc import Iterator, Sequence
from concurrent.futures import ProcessPoolExecutor
from itertools import repeat
from pathlib import Path

import numpy as np

ROOT = Path(__file__).parents[2]
sys.path[:0] = [str(ROOT / "experiments/any-arm"), str(ROOT / "scripts")]

import hand  # noqa: E402
import make_demonstrations as pushed  # noqa: E402

from ropaca import library, recorder  # noqa: E402
from ropaca.protocol import ParamValue, Pose, Refused, SceneObject  # noqa: E402
from ropaca.runtime import run as runtime  # noqa: E402
from ropaca.runtime.run import Options  # noqa: E402
from ropaca.safety import SafetyStop  # noqa: E402
from ropaca.sim import Simulation  # noqa: E402
from ropaca.types import TICK  # noqa: E402

APART = 100_000
FIRST = {"stack": 5_000_000, "put": 5_500_000}
SKILL = {"stack": "stack-cubes", "put": str(Path(__file__).parent / "put-red-cube")}
PARAMS: dict[str, dict[str, ParamValue]] = {
    "stack": {"top": "red cube", "bottom": "blue cube", "speed": 0.5},
    "put": {"speed": 0.5},
}
THERE = 0.22, 0.11  # where `put` puts it, in metres
STILL = 1.0  # seconds at the end, once the hand has let go and is this far above
ABOVE = 0.05
WIDE_OPEN = 0.95


def well_done(task: str, objects: Sequence[SceneObject], end: dict[str, Pose]) -> bool:
    """Whether the red cube is where it belongs, with some room to spare."""
    at = {thing.colour: np.array(end[thing.name].position) for thing in objects}
    if task == "put":
        return bool(np.linalg.norm(at["red"][:2] - THERE) < 0.025 and at["red"][2] < 0.02)
    gap = at["red"] - at["blue"]
    return bool(gap[2] > 0.015 and np.linalg.norm(gap[:2]) < 0.0125)


def scene(task: str, arm: str, seed: int, folder: Path) -> str:
    """Writes one example, or says why there is none."""
    robot, (skill_folder, skill) = library.arm(arm), library.skill(SKILL[task])
    # Every arm has the table and the camera that networks know.
    runtime.Simulation = lambda robot, objects=(), *, seed=0, area=None: hand.on_stage(  # type: ignore[assignment, attr-defined, misc]
        robot, objects, seed=seed
    )
    run = runtime.simulate(arm, robot, skill_folder, skill, PARAMS[task], Options(seed=seed))
    if run.result is None or not run.result.success:
        return "it failed"
    its, targets = hand.Hand(robot), recorder.targets(run)
    ways = np.array([its.numbers(row[:-1], row[-1]) for row in targets[:: round(0.1 / TICK)]])
    grip, height = ways[:, -1], ways[:, 2]
    opened = int(np.argmax(grip > WIDE_OPEN))
    if grip[opened] <= WIDE_OPEN:
        return "something stood beside it, so the hand opened only a little"
    shut = opened + int(np.argmax(grip[opened:] < WIDE_OPEN))
    free = shut + int(np.argmax(grip[shut:] > WIDE_OPEN))
    if free == shut or (grip[free:] < 0.5).any():
        return "it took more than one try"
    up = free + int(np.argmax(height[free:] > height[free] + ABOVE))
    if up == free:
        return "the hand never went up"
    every = round(0.1 / TICK)
    targets = targets[: up * every + every]
    targets = np.vstack([targets, np.repeat(targets[-1:], round(STILL / TICK), axis=0)])
    off = targets.copy()
    off[:, :-1] += pushed._pushes(targets, robot, np.random.default_rng(seed))
    qpos, then = [], []

    @contextlib.contextmanager
    def watch(simulation: Simulation) -> Iterator[None]:
        tick = 0

        def look() -> None:
            nonlocal tick
            if tick % every == 0 and tick + every < len(targets):
                qpos.append(simulation.data.qpos.astype(np.float32))
                then.append(targets[tick + every])
            tick += 1

        simulation.after_tick = look
        yield

    try:
        end = runtime.replay(run, robot, off, show=watch)
    except (Refused, SafetyStop):
        return "a push was more than this arm may do there"
    if not well_done(task, run.objects, end):
        return "with the pushes, it ended elsewhere"
    np.savez_compressed(
        folder / f"{arm}-{seed}.npz",
        arm=arm,
        seed=seed,
        objects=[thing.model_dump_json() for thing in run.objects],
        qpos=np.array(qpos),
        then=np.array(then, np.float32),  # the joints and the gripper, where they should be next
    )
    return "made"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("task", choices=SKILL)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--arms", nargs="+", required=True)
    parser.add_argument("--episodes", type=int, default=150, help="for each arm")
    parser.add_argument("--jobs", type=int, default=2)
    asked = parser.parse_args()
    asked.folder.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as home, ProcessPoolExecutor(asked.jobs) as pool:
        os.environ["ROPACA_HOME"] = home
        for number, arm in enumerate(asked.arms):
            seed, why = FIRST[asked.task] + number * APART, dict[str, int]()
            while (left := asked.episodes - why.get("made", 0)) > 0:
                seeds = range(seed, seed + min(left, 20))
                seed = seeds.stop
                for said in pool.map(
                    scene, repeat(asked.task), repeat(arm), seeds, repeat(asked.folder)
                ):
                    why[said] = why.get(said, 0) + 1
                print(f"{arm}: {why}", flush=True)


if __name__ == "__main__":
    main()
