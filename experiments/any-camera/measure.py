"""How far off are things in the corrected picture, in simulation and without any network?

    uv run python experiments/any-camera/measure.py --scenes 20
    uv run python experiments/any-camera/measure.py --scenes 20 --errors 5mm

Prints the tables of the README. A pixel is one of 640 in a row, and shows 1.3 mm of the table.
"""

import argparse
import contextlib
import math
import os
import sys
import tempfile
from collections import defaultdict
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import replace

import mujoco
import numpy as np
import stand

from ropaca import library, recorder
from ropaca.kinematics import Kinematics
from ropaca.perception import pictures, viewpoint
from ropaca.robot import TOOL
from ropaca.runtime.run import SETTLING, Options, replay, simulate
from ropaca.sim import Simulation, scene
from ropaca.types import TICK, Array, View

FIRST = 2_000_000
DISTANCES, ANGLES = (2, 5, 10, 20, 30), (2, 5, 10)  # centimetres and degrees
MOMENTS = ("at home", "above the cube", "at the grasp", "with the cube up")
SEEN = 60  # pixels of the cube that have to be visible, of about 500

type Numbers = dict[tuple[str, ...], list[float]]


def moves() -> Iterator[tuple[str, str, Array, Array]]:
    """A name for how far, one for the direction, the move in metres, and the turn."""
    _, _, rotation = stand.training()
    ways = {"up": np.array([0, 0, 1.0]), "right": rotation[:, 0], "nearer": rotation[:, 2]}
    opposite = {"up": "down", "right": "left", "nearer": "further"}
    yield "0 cm", "", np.zeros(3), np.eye(3)
    for far in DISTANCES:
        for name, way in ways.items():
            yield f"{far} cm", name, way * far / 100, np.eye(3)
            yield f"{far} cm", opposite[name], -way * far / 100, np.eye(3)
    for angle in ANGLES:
        for name, axis in {"down": (-1, 0, 0), "right": (0, 1, 0), "around": (0, 0, 1)}.items():
            yield f"{angle} degrees", name, np.zeros(3), stand.rotation(axis, angle)
            yield f"{angle} degrees", f"{name}, back", np.zeros(3), stand.rotation(axis, -angle)


def moments(targets: Array, seconds: float) -> list[int]:
    """The ticks at which to look."""
    kinematics = Kinematics(library.arm(stand.ARM))
    height = np.array([kinematics.tool(row[:-1]).position[2] for row in targets])
    first, last = round(SETTLING / TICK), round((SETTLING + seconds) / TICK) - 1
    low = first + int(height[first:last].argmin())
    above = int(np.flatnonzero(height[:low] > height[low] + 0.045).max())
    return [first, above, low, last]


def worse(simulation: Simulation, errors: str, chance: np.random.Generator) -> None:
    """Another mistake in what is known about the camera than the simulated one has anyway."""
    if errors == "usual":
        return
    eye, way = simulation.cameras["front"], chance.normal(size=3)
    way /= np.linalg.norm(way)
    eye._moved, eye._turned = np.zeros(3), np.eye(3)
    if errors == "5mm":
        eye._moved = 0.005 * way
    elif errors == "1deg":
        eye._turned = stand.rotation(way, 1)


def middle(light: Array) -> Array | None:
    """Of what is light in a picture. None if there is too little of it."""
    columns, rows = light.sum(axis=0, dtype=float), light.sum(axis=1, dtype=float)
    if columns.sum() < 255 * SEEN:
        return None
    return np.array([side @ np.arange(len(side)) / side.sum() for side in (columns, rows)])


def pixel(point: Array, view: View) -> Array:
    x, y, z = view.rotation.T @ (point - view.position)
    return pictures.bend(np.array([[x / z, y / z]]), view.lens)[0]


def through(place: Array, view: View, height: float) -> Array:
    """Where something at this place in the picture is once the picture is corrected."""
    ray = view.rotation @ [*pictures.straighten(place[None], view.lens)[0], 1]
    point = view.position + ray * (height - view.position[2]) / ray[2]
    lens, position, rotation = stand.training()
    return pixel(point, View(view.image, 0, lens, position, rotation))


class Eye:
    """Sees what belongs to the red cube and what to the arm, as light in two colours."""

    def __init__(self, simulation: Simulation, red: str) -> None:
        self._simulation, lens = simulation, stand.training()[0]
        self._renderer = mujoco.Renderer(simulation.model, lens.height, lens.width)
        self._renderer.enable_segmentation_rendering()
        self._red = simulation.model.geom(scene.OBJECT + red).id

    def look(self) -> np.ndarray:
        self._renderer.update_scene(self._simulation.data, stand.CAMERA)
        shape = self._renderer.render()[..., 0]
        owners = np.append(self._simulation._owners, 0)  # the last one is for the sky, which is -1
        light = np.stack([shape == self._red, owners[shape] == -1, np.zeros(shape.shape, bool)], -1)
        return 255 * light.astype(np.uint8)

    def close(self) -> None:
        self._renderer.close()


def compare(simulation: Simulation, eye: Eye, moment: str, heights: list[float]) -> Numbers:
    found: Numbers = defaultdict(list)
    lens, position, rotation = stand.training()
    tips = simulation.data.site(TOOL).xpos.copy()
    stand.put(simulation)
    real = eye.look()
    cube, hand = middle(real[..., 0]), pixel(tips, View(real, 0, lens, position, rotation))
    for far, way, move, turn in moves():
        stand.put(simulation, move, turn)
        camera = simulation.data.camera(stand.CAMERA)
        now = replace(simulation.cameras["front"].take(), image=eye.look())
        truth = replace(now, position=camera.xpos, rotation=camera.xmat.reshape(3, 3) @ stand.TURN)
        tips_now = pixel(tips, truth)

        def note(how: str, what: str, value: float, far: str = far, way: str = way) -> None:
            found[far, way, moment, how, what].append(value)

        note("as it is", "tips", math.dist(tips_now, hand))
        views = {"as it is": now, **{f"{1000 * z:g} mm": stand.corrected(now, z) for z in heights}}
        for how, view in views.items():
            seen = middle(view.image[..., 0])
            if cube is not None:
                note(how, "lost", seen is None)
                if seen is not None:
                    note(how, "cube", math.dist(seen, cube))
            arm, before = view.image[..., 1] > 127, real[..., 1] > 127
            note(how, "arm", (arm & before).sum() / (arm | before).sum())
        for z in heights:
            note(f"{1000 * z:g} mm", "tips", math.dist(through(tips_now, now, z), hand))
        x, y = viewpoint._places(now, lens, position, rotation, stand.HEIGHT).T
        outside = (x <= 0) | (x >= lens.width - 1) | (y <= 0) | (y >= lens.height - 1)
        note("as it is", "unseen", outside.mean())
    return found


def measure(seed: int, errors: str, heights: list[float]) -> Numbers:
    robot, (folder, skill) = library.arm(stand.ARM), library.skill("pick-cube")
    params = {"object": "red cube", "speed": 0.5}
    run = simulate(stand.ARM, robot, folder, skill, params, Options(seed=seed))
    targets = recorder.targets(run)
    when = dict(zip(moments(targets, run.seconds), MOMENTS, strict=True))
    red = next(thing.name for thing in run.objects if thing.colour == "red")
    found: Numbers = {}

    @contextlib.contextmanager
    def watch(simulation: Simulation) -> Iterator[None]:
        worse(simulation, errors, np.random.default_rng(seed))
        eye, tick = Eye(simulation, red), 0

        def look() -> None:
            nonlocal tick
            if tick in when:
                for key, values in compare(simulation, eye, when[tick], heights).items():
                    found.setdefault(key, []).extend(values)
            tick += 1

        simulation.after_tick = look
        try:
            yield
        finally:
            eye.close()

    replay(run, robot, targets[: max(when) + 1], show=watch)
    return found


def show(found: Numbers, heights: list[float]) -> None:
    fars = list(dict.fromkeys(key[0] for key in found))
    planes = [f"{1000 * z:g} mm" for z in heights]

    def cell(what: str, how: str, far: str, moments: Sequence[str], way: str = "") -> str:
        values = [
            value
            for key, values in found.items()
            if key[0] == far
            and way in ("", key[1])
            and key[2] in moments
            and key[3:] == (how, what)
            for value in values
        ]
        if not values:
            return "-"
        if what in ("lost", "unseen", "arm"):
            return f"{100 * np.mean(values):.0f}%"
        return f"{np.median(values):.1f} / {np.quantile(values, 0.9):.1f}"

    def table(head: Sequence[str], rows: Iterable[Sequence[str]]) -> None:
        print("\n|", " | ".join(head), "|\n|", " | ".join("---" for _ in head), "|")
        for row in rows:
            print("|", " | ".join(row), "|")

    print("Pixels off: the middle one of all, and 9 of 10 are at most the second.")
    down, best = MOMENTS[:3], planes[0]
    table(
        ["Moved", "Cube as it is", *(f"cube, plane {z}" for z in planes), "cube gone", "not seen"],
        (
            [
                far,
                *(cell("cube", how, far, down) for how in ("as it is", *planes)),
                cell("lost", best, far, down),
                cell("unseen", "as it is", far, MOMENTS),
            ]
            for far in fars
        ),
    )
    table(
        ["Moved", *(f"tips {when}" for when in MOMENTS), "tips at the grasp, as it is", "arm"],
        (
            [
                far,
                *(cell("tips", best, far, [when]) for when in MOMENTS),
                cell("tips", "as it is", far, [MOMENTS[2]]),
                f"{cell('arm', best, far, MOMENTS)}, {cell('arm', 'as it is', far, MOMENTS)}",
            ]
            for far in fars
        ),
    )
    ways = list(dict.fromkeys(key[:2] for key in found if key[0].endswith("cm") and key[1]))
    table(
        ["Moved", "", "cube", "tips at the grasp", "cube gone", "not seen"],
        (
            [
                far,
                way,
                cell("cube", best, far, down, way),
                cell("tips", best, far, [MOMENTS[2]], way),
                cell("lost", best, far, down, way),
                cell("unseen", "as it is", far, MOMENTS, way),
            ]
            for far, way in ways
        ),
    )


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--scenes", type=int, default=20)
    parser.add_argument("--errors", choices=["usual", "none", "5mm", "1deg"], default="usual")
    asked = parser.parse_args()
    heights = [stand.HEIGHT, 0.0] if asked.errors == "usual" else [stand.HEIGHT]
    found: Numbers = {}
    with tempfile.TemporaryDirectory() as home:
        os.environ["ROPACA_HOME"] = home
        for seed in range(FIRST, FIRST + asked.scenes):
            for key, values in measure(seed, asked.errors, heights).items():
                found.setdefault(key, []).extend(values)
            print(f"{seed} done", file=sys.stderr, flush=True)
    show(found, heights)


if __name__ == "__main__":
    main()
