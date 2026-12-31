"""Makes the examples: `pick-cube` on several arms, written down as pictures and places of the hand.

    python experiments/any-arm/make_examples.py FOLDER --arms so101 rx200 wx250s panda

This needs LeRobot, as `scripts/make_demonstrations.py` does, which makes each example. Then the
joint angles become the numbers in `ropaca.runtime.hand`.
"""

import argparse
import itertools
import os
import sys
import tempfile
from collections.abc import Callable, Sequence
from concurrent.futures import ProcessPoolExecutor
from itertools import repeat
from pathlib import Path
from typing import Any, NamedTuple

import numpy as np
from numpy.typing import NDArray

HERE = Path(__file__).parent
sys.path[:0] = [str(HERE), str(HERE.parents[1] / "scripts")]

import hand  # noqa: E402
import make_demonstrations as one_arm  # noqa: E402

from ropaca import library  # noqa: E402
from ropaca.protocol import SceneObject  # noqa: E402
from ropaca.robot import Robot  # noqa: E402
from ropaca.runtime import run  # noqa: E402
from ropaca.sim import Simulation  # noqa: E402
from ropaca.types import View  # noqa: E402

# Every arm has seeds of its own from here on, so no two examples show the same scene.
APART = 100_000


class Example(NamedTuple):
    pictures: NDArray[np.uint8]
    states: NDArray[np.float32]  # where the hand was
    actions: NDArray[np.float32]  # where it should be one picture later
    qpos: NDArray[np.float32]  # how the arm and all things stood in each picture, for MuJoCo
    objects: tuple[SceneObject, ...]

    def save_scene(self, file: Path, arm: str, seed: int) -> None:
        """All it takes to make the pictures again, also from somewhere else."""
        objects = [thing.model_dump_json() for thing in self.objects]
        np.savez_compressed(file, arm=arm, seed=seed, objects=objects, qpos=self.qpos)


def example(
    arm: str, seed: int, camera_of: Callable[[Simulation], Callable[[], View]] | None = None
) -> Example | None:
    """None if `pick-cube` failed. `camera_of` can replace the camera that makes the pictures, but
    not the one that `pick-cube` looks through."""
    simulations = itertools.count()
    qpos: list[NDArray[np.float32]] = []
    things: tuple[SceneObject, ...] = ()

    def watched(
        robot: Robot, objects: Sequence[SceneObject] = (), *, seed: int = 0, area: object = None
    ) -> Simulation:
        nonlocal things  # and `area` is the same for all here
        simulation = hand.on_stage(robot, objects, seed=seed)
        camera = simulation.cameras["front"]
        take, things = camera.take, tuple(objects)
        qpos.clear()  # `pick-cube` runs in the first simulation. The pictures are from the second
        if next(simulations) and camera_of:
            take = camera_of(simulation)

        def look() -> View:
            qpos.append(simulation.data.qpos.astype(np.float32))
            return take()

        camera.take = look  # type: ignore[method-assign]
        return simulation

    one_arm.ARM = arm
    run.Simulation = watched  # type: ignore[assignment, attr-defined]
    episode = one_arm.demonstrate(seed)
    if episode is None:
        return None
    pictures, *rows = episode
    its = hand.Hand(library.arm(arm))
    states, actions = (
        np.array([its.numbers(np.radians(row[:-1]), row[-1] / 100) for row in part], np.float32)
        for part in rows
    )
    return Example(pictures, states, actions, np.array(qpos), things)


def created(folder: Path) -> Any:
    """An empty LeRobot dataset."""
    from lerobot.datasets.lerobot_dataset import LeRobotDataset

    numbers: dict[str, Any] = {
        "dtype": "float32",
        "shape": (len(hand.NAMES),),
        "names": hand.NAMES,
    }
    picture = {"dtype": "video", "shape": (240, 320, 3), "names": ["height", "width", "channels"]}
    return LeRobotDataset.create(
        repo_id=f"local/{folder.name}",
        root=folder,
        fps=hand.RATE,
        robot_type="ropaca_any_simulated",
        features={
            "observation.images.front": picture,
            "observation.state": numbers,
            "action": numbers,
        },
    )


def add(
    dataset: Any,
    pictures: NDArray[np.uint8],
    states: NDArray[np.float32],
    actions: NDArray[np.float32],
) -> None:
    for image, state, action in zip(pictures, states, actions, strict=True):
        dataset.add_frame(
            {
                "observation.images.front": image,
                "observation.state": state,
                "action": action,
                "task": one_arm.TASK,
            }
        )
    dataset.save_episode()


def main(example: Callable[[str, int], Example | None] = example) -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("folder", type=Path)
    parser.add_argument("--arms", nargs="+", required=True)
    parser.add_argument("--episodes", type=int, default=150, help="for each arm")
    parser.add_argument("--jobs", type=int, default=2)
    parser.add_argument("--only", nargs="+", help="these of the arms, each with its usual seeds")
    asked = parser.parse_args()

    dataset = created(asked.folder)
    scenes = asked.folder / "scenes"
    scenes.mkdir()
    with (
        tempfile.TemporaryDirectory() as home,  # not among the runs of whoever starts this
        ProcessPoolExecutor(asked.jobs) as pool,
    ):
        os.environ["ROPACA_HOME"] = home
        for number, arm in enumerate(asked.arms):
            if asked.only and arm not in asked.only:
                continue
            seed, done, failed = one_arm.FIRST + number * APART, 0, []
            while done < asked.episodes:
                seeds = range(seed, seed + min(20, asked.episodes - done))
                seed = seeds.stop
                run_all = pool.map if asked.jobs > 1 else map  # with one job, in this process
                episodes = run_all(example, repeat(arm), seeds)
                for each, episode in zip(seeds, episodes, strict=True):
                    if episode is None:
                        failed.append(each)
                        continue
                    add(dataset, *episode[:3])
                    episode.save_scene(scenes / f"{arm}-{each}.npz", arm, each)
                    done += 1
            print(f"{arm}: {done} examples. {len(failed)} runs failed: {failed}", flush=True)
    dataset.finalize()
    print(f"{dataset.num_frames} pictures")


if __name__ == "__main__":
    main()
