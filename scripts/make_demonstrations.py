"""Makes the examples that `pick-red-cube` learns from: `pick-cube` does it, and a camera watches.

    python scripts/make_demonstrations.py FOLDER --episodes 300

This needs LeRobot, so it runs in an environment of its own and not in ropaca's. FOLDER becomes a
LeRobot dataset. Everything in it is simulated.

Each run happens twice. The first time counts, and the second repeats its commands with pictures.
Meanwhile something pushes the arm off its way now and then, and what gets written down is the right
way. `pick-cube` itself never goes wrong. A model that only saw that would never learn to look where
the cube is once the arm has turned towards it, and its small mistakes would add up.

The seeds begin at 1,000,000, and `ropaca test` only draws smaller ones. So nobody ever tests with a
scene that is in here.
"""

import argparse
import contextlib
import os
import tempfile
from collections.abc import Iterator
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from typing import Any

import numpy as np
from numpy.typing import NDArray

ARM, SKILL, TASK = "so101", "pick-cube", "Pick up the red cube"
PARAMS: dict[str, str | float] = {"object": "red cube", "speed": 0.5}
FIRST = 1_000_000
RATE = 10  # pictures a second
STILL = 1.0  # seconds at the end, so that it learns to hold the cube up
UP = 0.03  # metres, as in the check `object_lifted`
PUSH = 6.0  # degrees at most, for each joint
# Seconds: how long a push takes to build up and to fade, and how long before the grasp they end.
RAMP, CALM = 0.4, 0.6

type Episode = tuple[NDArray[np.uint8], NDArray[np.float32], NDArray[np.float32]]


def demonstrate(seed: int) -> Episode | None:
    """Pictures, where the arm was, and where it should be one picture later. None if it failed."""
    from ropaca import library, recorder
    from ropaca.protocol import Refused
    from ropaca.runtime.run import SETTLING, Options, replay, simulate
    from ropaca.safety import SafetyStop
    from ropaca.sim import Simulation
    from ropaca.types import TICK

    robot, (folder, skill) = library.arm(ARM), library.skill(SKILL)
    run = simulate(ARM, robot, folder, skill, PARAMS, Options(seed=seed))
    if run.result is None or not run.result.success:
        return None
    # Without the way home. The skill has ended by then.
    targets = recorder.targets(run)[: round((SETTLING + run.seconds) / TICK)]
    targets = np.vstack([targets, np.repeat(targets[-1:], round(STILL / TICK), axis=0)])
    every = round(1 / RATE / TICK)
    pushed = targets.copy()
    pushed[:, :-1] += _pushes(targets, robot, np.random.default_rng(seed))
    pictures, states, actions = [], [], []

    @contextlib.contextmanager
    def watch(simulation: Simulation) -> Iterator[None]:
        tick = 0

        def look() -> None:
            nonlocal tick
            if tick % every == 0 and tick + every < len(targets):
                image = simulation.cameras["front"].take().image
                height, width, _ = image.shape
                blocks = image.reshape(height // 2, 2, width // 2, 2, 3)
                pictures.append(blocks.mean(axis=(1, 3)).round().astype(np.uint8))
                state = simulation.read()
                states.append(_numbers(np.append(state.joints, state.gripper)))
                actions.append(_numbers(targets[tick + every]))
            tick += 1

        simulation.after_tick = look
        yield

    try:
        end = replay(run, robot, pushed, show=watch)
    except (Refused, SafetyStop):  # a push was more than this arm may do there
        return None
    red = next(thing.name for thing in run.objects if thing.colour == "red")
    if end[red].position[2] < UP:
        return None
    return np.array(pictures), np.array(states), np.array(actions)


def _pushes(
    targets: NDArray[np.float64], robot: Any, chance: np.random.Generator
) -> NDArray[np.float64]:
    """How far off each joint is in each tick, in radians. Once the hand goes down, only the joints
    that turn it sideways get pushed, or it would hit the table."""
    from ropaca.kinematics import Kinematics
    from ropaca.types import TICK

    kinematics = Kinematics(robot)
    height = np.array([kinematics.tool(row[:-1]).position[2] for row in targets])
    grasp = int(height.argmin())
    down = int(np.flatnonzero(height[:grasp] > height[grasp] + 0.05).max(initial=0))
    off, ramp, start = np.zeros_like(targets[:, :-1]), round(RAMP / TICK), 0
    while True:
        start += round(chance.uniform(0.1, 0.6) / TICK)
        stay = round(chance.uniform(0.1, 0.6) / TICK)
        end = start + 2 * ramp + stay
        if end > grasp - round(CALM / TICK):
            return off
        rise = 0.5 - 0.5 * np.cos(np.pi * np.arange(ramp) / ramp)
        shape = np.concatenate([rise, np.ones(stay), rise[::-1]])
        push = np.radians(chance.uniform(-PUSH, PUSH, off.shape[1]))
        if end > down:
            push[1:-1] = 0
        off[start:end] = shape[:, None] * push
        start = end


def _numbers(row: NDArray[np.float64]) -> NDArray[np.float32]:
    """In degrees, and the gripper from 0 to 100, as LeRobot has them."""
    return np.append(np.degrees(row[:-1]), 100 * row[-1]).astype(np.float32)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("folder", type=Path)
    parser.add_argument("--episodes", type=int, default=300)
    parser.add_argument("--jobs", type=int, default=4)
    asked = parser.parse_args()

    from lerobot.datasets.lerobot_dataset import LeRobotDataset

    from ropaca import library

    names = [joint.name for joint in library.arm(ARM).profile.joints]
    names = [f"{name}.pos" for name in (*names, "gripper")]
    numbers: dict[str, Any] = {"dtype": "float32", "shape": (len(names),), "names": names}
    picture = {"dtype": "video", "shape": (240, 320, 3), "names": ["height", "width", "channels"]}
    dataset = LeRobotDataset.create(
        repo_id=f"local/{asked.folder.name}",
        root=asked.folder,
        fps=RATE,
        robot_type=f"ropaca_{ARM}_simulated",
        features={
            "observation.images.front": picture,
            "observation.state": numbers,
            "action": numbers,
        },
    )
    failed = []
    with (
        tempfile.TemporaryDirectory() as home,  # not among the runs of whoever starts this
        ProcessPoolExecutor(asked.jobs) as pool,
    ):
        os.environ["ROPACA_HOME"] = home
        seed = FIRST
        while dataset.num_episodes < asked.episodes:
            seeds = range(seed, seed + min(40, asked.episodes - dataset.num_episodes))
            seed = seeds.stop
            for number, episode in zip(seeds, pool.map(demonstrate, seeds), strict=True):
                if episode is None:
                    failed.append(number)
                    continue
                for image, state, action in zip(*episode, strict=True):
                    dataset.add_frame(
                        {
                            "observation.images.front": image,
                            "observation.state": state,
                            "action": action,
                            "task": TASK,
                        }
                    )
                dataset.save_episode()
            print(f"{dataset.num_episodes} of {asked.episodes}")
    dataset.finalize()
    print(f"{dataset.num_frames} pictures. {len(failed)} runs failed and aren't in here: {failed}")


if __name__ == "__main__":
    main()
