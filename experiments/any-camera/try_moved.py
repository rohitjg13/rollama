"""How well does a trained network work when the camera stands somewhere else, in simulation?

    python experiments/any-camera/try_moved.py answers SKILL --scenes 40 --save FILE
    python experiments/any-camera/try_moved.py runs SKILL --scenes 40 --save FILE
    python experiments/any-camera/try_moved.py show FILE...

SKILL is the folder of a learned skill for the SO-101 with its weights, such as `pick-red-cube`.
This needs LeRobot, so it runs in the environment of `ropaca run` with this ropaca in PYTHONPATH.
It only uses the processor. FILE gets a line of JSON for each result.
"""

import argparse
import contextlib
import functools
import json
import math
import os
import tempfile
import threading
from collections import defaultdict
from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path
from typing import Any

import numpy as np
import stand
from measure import Eye, moments

from ropaca import frames, library, protocol, recorder
from ropaca.kinematics import Kinematics
from ropaca.matcher import Trials
from ropaca.protocol import Pose, Refused
from ropaca.runtime.controller import Controller
from ropaca.runtime.planner import GAP
from ropaca.runtime.run import SETTLING, Options, lay_out, planner_for, replay, simulate
from ropaca.runtime.session import Session
from ropaca.safety import SafetyLayer, SafetyStop
from ropaca.sim import Simulation
from ropaca.types import TICK, Array, View
from ropaca.worker import policy

FIRST = 2_000_000
# How far the camera moves, in centimetres, and how far it turns, in degrees.
CASES = [(0, 0), (2, 0), (5, 0), (10, 0), (20, 0), (30, 0), (0, 5), (10, 5), (20, 5)]
# Where a cube should be in the hand of an SO-101, from the tool's place along its +y: in the
# middle of a 25 mm cube that the finger which doesn't move just misses.
BESIDE = 0.0125 + GAP
EVERY = 1.0  # seconds between two pictures for `answers`
# The last one only works in a simulation. It shows what a better picture of the arm would bring.
HOWS = ("as it is", "corrected", "corrected, with the real arm")


def elsewhere(simulation: Simulation, seed: int, far: float, turned: float) -> None:
    """Move the camera in a direction that only depends on the seed, and turn it likewise."""
    chance = np.random.default_rng(seed)
    way, axis = chance.normal(size=(2, 3))
    move = far / 100 * way / np.linalg.norm(way)
    stand.put(simulation, move, stand.rotation(axis, turned))


class Elsewhere:
    """A camera that was moved, and what is done with its pictures."""

    def __init__(
        self, simulation: Simulation, red: str, seed: int, far: float, turned: float, how: str
    ) -> None:
        self._simulation, self._eye = simulation, simulation.cameras["front"]
        self._shapes, self._how = Eye(simulation, red), how
        self._move = functools.partial(elsewhere, simulation, seed, far, turned)

    def take(self) -> View:
        self._move()
        view = self._eye.take()
        if self._how == HOWS[0]:
            return view
        new = stand.corrected(view)
        if self._how == HOWS[1]:
            return new
        moved = stand.corrected(replace(view, image=self._shapes.look())).image
        stand.put(self._simulation)
        arm = (self._shapes.look() | moved)[..., 1:2] > 0
        return replace(new, image=np.where(arm, self._eye.take().image, new.image))

    def close(self) -> None:
        self._shapes.close()


def grip(pose: Pose) -> Array:
    """Where this hand would hold the middle of a cube."""
    assert pose.rotation is not None  # noqa: S101 - where the tool is always has one
    return np.array(pose.position) + BESIDE * frames.matrix(pose.rotation)[:, 1]


class Direct:
    """The worker's side of a run, in the same process, so that the model is loaded only once."""

    def __init__(self) -> None:
        self.session: Session | None = None
        self._shared = np.empty(0, np.uint8)

    def share(self, image: policy.Image) -> tuple[int, ...]:
        self._shared = image.ravel()
        return image.shape

    def image(self, shape: tuple[int, int, int], at: int = 0) -> policy.Image:
        return self._shared[at : at + math.prod(shape)].reshape(shape)

    def ask(self, request: Any) -> Any:
        assert self.session is not None  # noqa: S101
        return self.session.handle(request)


@functools.cache
def on_the_table(folder: Path, seed: int) -> tuple[protocol.SceneObject, ...]:
    robot, (_, skill) = library.arm(stand.ARM), library.read(folder / "skill.yaml")
    return lay_out(robot, folder, skill, {}, [seed], threading.Event())[0]


def attempt(
    model: policy.Policy, folder: Path, seed: int, far: float, turned: float, how: str
) -> dict[str, Any]:
    """One run, as `ropaca test` does it."""
    robot, (_, skill) = library.arm(stand.ARM), library.read(folder / "skill.yaml")
    objects = on_the_table(folder, seed)
    simulation = Simulation(robot, objects, seed=seed)
    safety, direct, sent = SafetyLayer(simulation, robot), Direct(), []
    red = next(thing for thing in objects if thing.colour == "red")
    camera = Elsewhere(simulation, red.name, seed, far, turned, how)
    try:
        safety.connect()
        safety.enable()
        with Controller(
            safety,
            live=False,
            limit=skill.success.timeout_s,
            stop=threading.Event(),
            on_tick=lambda state, told: sent.append([*state.joints, told.gripper]),
        ) as controller:
            direct.session = Session(
                planner_for(robot, skill),
                controller,
                {"front": camera},
                skill,
                {},
                speed=1,
                share=direct.share,
                say=lambda text: None,
                simulation=simulation,
            )
            controller.wait(SETTLING)
            result = policy.run(direct, model)
    except (Refused, SafetyStop) as error:
        result = protocol.Result(success=False, code=error.code, message=str(error))
    finally:
        camera.close()
        safety.disconnect()
    kinematics, way = Kinematics(robot), np.array(sent)
    opened = int(np.argmax(way[:, -1] > 0.9 * way[:, -1].max()))
    places = np.array([grip(kinematics.tool(row[:-1])) for row in way[opened:]])
    low = places[places[:, 2].argmin()]
    return {
        "worked": bool(result.success),
        "code": result.code,
        "beside": 1000 * math.dist(low[:2], red.position[:2]),
        "height": 1000 * float(low[2]),
    }


def answers(model: policy.Policy, seed: int) -> Iterator[dict[str, Any]]:
    """Where the network sends the hand within the next second, with pictures of the same moment
    from several cameras: how far from its answer to a real picture from the training's place.

    To see what a difference comes from, two more pictures are put together from the real and the
    corrected one: the corrected one with the real arm, and the real one with the corrected arm.
    """
    robot, (folder, skill) = library.arm(stand.ARM), library.skill("pick-cube")
    params = {"object": "red cube", "speed": 0.5}
    run = simulate(stand.ARM, robot, folder, skill, params, Options(seed=seed))
    targets, kinematics = recorder.targets(run), Kinematics(robot)
    first, _, low, _ = moments(targets, run.seconds)
    red = next(thing.name for thing in run.objects if thing.colour == "red")
    found: list[dict[str, Any]] = []

    @contextlib.contextmanager
    def watch(simulation: Simulation) -> Iterator[None]:
        eye, shapes, tick = simulation.cameras["front"], Eye(simulation, red), 0

        def look() -> None:
            nonlocal tick
            tick += 1
            if tick < first or tick > low or (tick - first) % round(EVERY / TICK):
                return
            state = simulation.read()
            numbers = (*np.degrees(state.joints).tolist(), 100 * state.gripper)

            def answer(view: View) -> Array:
                last = np.array(model(numbers, {"front": view.image})[-1])
                return grip(kinematics.tool(np.radians(last[:-1])))

            stand.put(simulation)
            real, arm = eye.take(), shapes.look()[..., 1:2] > 0
            before = answer(real)

            def note(far: float, turned: float, how: str, view: View) -> None:
                off = 1000 * math.dist(answer(view)[:2], before[:2])
                found.append({"case": [far, turned], "how": how, "off": off, "tick": tick})

            note(0, 0, "real", eye.take())
            for far, turned in CASES:
                elsewhere(simulation, seed, far, turned)
                view = eye.take()
                note(far, turned, "as it is", view)
                new = stand.corrected(view)
                note(far, turned, "corrected", new)
                moved = stand.corrected(replace(view, image=shapes.look())).image[..., 1:2] > 0
                for how, ours, others in (
                    ("corrected, with the real arm", real, new),
                    ("real, with the corrected arm", new, real),
                ):
                    image = np.where(arm | moved, ours.image, others.image)
                    note(far, turned, how, replace(new, image=image))

        simulation.after_tick = look
        try:
            yield
        finally:
            shapes.close()

    replay(run, robot, targets[: low + 1], show=watch)
    yield from found


def load(folder: Path) -> policy.Policy:
    import torch

    torch.set_num_threads(3)
    skill = library.read(folder / "skill.yaml")[1]
    job = protocol.LoadPolicy(
        folder=str((folder / skill.model.weights).resolve()),
        images=skill.model.inputs.images,
        state=len(skill.model.inputs.state),
        action=len(skill.model.outputs.action),
        device="cpu",
    )
    return policy.load(job)[0]


def apart(mine: dict[Any, dict[str, Any]], other: dict[Any, dict[str, Any]]) -> str:
    """In how many of the same scenes only this worked and only the other, and how likely such a
    difference would be by chance alone."""
    both = [(mine[key]["worked"], other[key]["worked"]) for key in mine if key in other]
    here, there = both.count((True, False)), both.count((False, True))
    ways = sum(math.comb(here + there, i) for i in range(min(here, there) + 1))
    return f"{here} : {there}, p = {min(1, 2 * ways / 2 ** (here + there)):.2g}"


def show(files: list[Path]) -> None:
    """For `runs`, the last two columns compare with the uncorrected picture, and with the usual
    place."""
    rows = [json.loads(line) for file in files for line in file.read_text().splitlines()]
    cases = list(dict.fromkeys((*row["case"], row["how"]) for row in rows))
    of: dict[Any, dict[int, dict[str, Any]]] = defaultdict(dict)
    for row in rows:
        of[(*row["case"], row["how"])][row["seed"], row.get("tick")] = row
    for far, turned, how in cases:
        mine = of[far, turned, how]
        name = f"| {far} cm, {turned} degrees | {how} |"
        if "off" in next(iter(mine.values())):
            off = [row["off"] for row in mine.values()]
            print(name, f"{np.median(off):.0f} / {np.quantile(off, 0.9):.0f} mm | {len(off)} |")
            continue
        worked, beside = (
            np.array([row[what] for row in mine.values()]) for what in ("worked", "beside")
        )
        low, high = Trials(int(worked.sum()), len(worked)).likely
        chance = np.random.default_rng(0)
        middles = np.median(chance.choice(beside, (2000, len(beside))), axis=1)
        least, most = np.quantile(middles, (0.025, 0.975))
        print(
            name,
            f"{worked.sum()} of {len(worked)}, likely {100 * low:.0f}-{100 * high:.0f}% |",
            f"{np.median(beside):.0f} mm, likely {least:.0f}-{most:.0f} |",
            f"{apart(mine, of[far, turned, HOWS[0]])} | {apart(mine, of[0, 0, HOWS[0]])} |",
        )


def case(text: str) -> tuple[int, int]:
    far, turned = map(int, text.split(","))
    return far, turned


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("what", choices=["answers", "runs", "show"])
    parser.add_argument("paths", type=Path, nargs="+")
    parser.add_argument("--scenes", type=int, default=40)
    parser.add_argument("--save", type=Path)
    parser.add_argument("--cases", nargs="+", default=CASES, type=case, help="such as 10,5")
    parser.add_argument("--how", nargs="+", default=HOWS[:2], choices=HOWS)
    asked = parser.parse_args()
    if asked.what == "show":
        show(asked.paths)
        return
    folder = asked.paths[0].resolve()
    model = load(folder)
    done = set()
    if asked.save.exists():  # go on where it was interrupted
        lines = map(json.loads, asked.save.read_text().splitlines())
        done = {(row["seed"], *row["case"], row["how"]) for row in lines}

    def save(seed: int, row: dict[str, Any]) -> None:
        with asked.save.open("a") as file:
            print(json.dumps({"seed": seed, **row}), file=file)

    with tempfile.TemporaryDirectory() as home:
        os.environ["ROPACA_HOME"] = home
        for seed in range(FIRST, FIRST + asked.scenes):
            if asked.what == "answers":
                if (seed, 0, 0, "real") not in done:
                    for row in answers(model, seed):
                        save(seed, row)
                continue
            for far, turned in asked.cases:
                for how in asked.how:
                    if (seed, far, turned, how) not in done:
                        end = attempt(model, folder, seed, far, turned, how)
                        save(seed, {"case": [far, turned], "how": how, **end})


if __name__ == "__main__":
    main()
