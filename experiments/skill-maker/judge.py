"""Judges the five robot skills of the go/no-go test, by where the cubes really are.

    uv run experiments/skill-maker/judge.py push-into-square --trials 20

It is `ropaca test` with another judge. All options are the same, and `ropaca logs` shows the runs.
"""

import itertools
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any, NamedTuple

import numpy as np

from ropaca import frames
from ropaca.protocol import Pose, Result
from ropaca.robot import PREFIX
from ropaca.runtime import session
from ropaca.sim import Simulation
from ropaca.sim.scene import OBJECT
from ropaca.types import Array, JointTargets

CUBE = 0.025  # metres, like everything here
CORNERS: Array = np.array(list(itertools.product((-1, 1), repeat=3))) * CUBE / 2

SQUARE, WIDTH = np.array([0.20, 0.10]), 0.10
FLAT = 0.003  # how far a cube may be from the height at which it lies on the table or on another
STRAIGHT, TOGETHER = 0.010, 0.12  # a row: how crooked it may be, and how far apart neighbours are


class Cube(NamedTuple):
    colour: str
    pose: Pose
    held: bool = False  # whether the arm touches it now

    @property
    def place(self) -> Array:
        return np.array(self.pose.position)

    @property
    def corners(self) -> Array:
        turn = frames.matrix(self.pose.rotation or (1, 0, 0, 0))
        corners: Array = self.place + CORNERS @ turn.T
        return corners

    @property
    def on_the_table(self) -> bool:
        return bool(abs(self.place[2] - CUBE / 2) < FLAT)


type Check = Callable[[list[Cube], list[str]], str]


def push(cubes: list[Cube], touched: list[str]) -> str:
    (red,) = cubes
    if not red.on_the_table:
        return "The red cube isn't on the table."
    inside = (abs(red.corners[:, :2] - SQUARE) <= WIDTH / 2).all()
    return "" if inside else "The red cube isn't completely in the square."


def stack(cubes: list[Cube], touched: list[str]) -> str:
    red, blue = sorted(cubes, key=lambda cube: cube.colour != "red")
    if red.held or blue.held:
        return "The arm still touches a cube."
    over = red.place - blue.place
    on_top = np.linalg.norm(over[:2]) < CUBE / 2 and abs(over[2] - CUBE) < FLAT
    return "" if on_top and blue.on_the_table else "The red cube isn't on top of the blue cube."


def sort(cubes: list[Cube], touched: list[str]) -> str:
    if why := _put_down(cubes):
        return why
    for cube in cubes:
        left = cube.corners[:, 1] > 0
        if not (left if cube.colour == "red" else ~left).all():
            return f"A {cube.colour} cube isn't on its side."
    return ""


def line_up(cubes: list[Cube], touched: list[str]) -> str:
    if why := _put_down(cubes):
        return why
    places = [cube.place[:2] for cube in cubes]
    # The two that are furthest apart are the ends.
    one, other = max(
        itertools.combinations(range(3), 2), key=lambda ends: _apart(*(places[i] for i in ends))
    )
    start, end, middle = places[one], places[other], places[3 - one - other]
    along = (end - start) / _apart(start, end)
    off = abs(along[0] * (middle - start)[1] - along[1] * (middle - start)[0])
    if off > STRAIGHT:
        return "The cubes aren't in a straight line."
    if max(_apart(start, middle), _apart(middle, end)) > TOGETHER:
        return "The cubes are too far apart to be a row."
    return ""


def touch(cubes: list[Cube], touched: list[str]) -> str:
    if touched == ["red", "green", "blue"]:
        return ""
    return f"The arm touched {', then '.join(touched) or 'nothing'}."


CHECKS: dict[str, Check] = {
    "push-into-square": push,
    "stack-red-on-blue": stack,
    "sort-by-colour": sort,
    "line-up": line_up,
    "touch-in-order": touch,
}


def _put_down(cubes: list[Cube]) -> str:
    if any(cube.held for cube in cubes):
        return "The arm still touches a cube."
    return "" if all(cube.on_the_table for cube in cubes) else "A cube isn't flat on the table."


def _apart(one: Array, other: Array) -> float:
    return float(np.linalg.norm(one - other))


def touching(simulation: Simulation) -> list[str]:
    """The names of the things that any part of the arm touches now."""
    model, found = simulation.model, []
    for contact in simulation.data.contact:
        names = sorted(model.body(model.geom_bodyid[geom]).name for geom in contact.geom)
        if names[0].startswith(PREFIX) and names[1].startswith(OBJECT):
            found.append(names[1].removeprefix(OBJECT))
    return found


def judge(run: Any) -> Result:
    """Takes the place of `Session._judge`. The first answer is final, so asking doesn't help."""
    if not hasattr(run, "answer"):
        run._controller.wait(session.STEADY)
        simulation = run._simulation
        held, truth = touching(simulation), simulation.truth()
        cubes = [
            Cube(thing.colour, truth[thing.name], thing.name in held)
            for thing in simulation.objects
        ]
        colours = {thing.name: thing.colour for thing in simulation.objects}
        touched = [colours[name] for name in getattr(simulation, "touched", [])]
        why = CHECKS[run._skill.name](cubes, touched)
        run.answer = Result(success=not why, message=why)
    answer: Result = run.answer
    return answer


def write(simulation: Any, targets: JointTargets) -> None:
    """Takes the place of `Simulation.write`, and remembers what the arm touches first."""
    WRITE(simulation, targets)
    simulation.touched = list(
        dict.fromkeys([*getattr(simulation, "touched", []), *touching(simulation)])
    )


WRITE = Simulation.write
# The trials run in processes of their own, and each one loads this file under the second name.
if __name__ in ("__main__", "__mp_main__"):
    setattr(Simulation, "write", write)  # noqa: B010 - mypy doesn't want it any other way
    setattr(session.Session, "_judge", judge)  # noqa: B010

if __name__ == "__main__":
    from ropaca.cli import app

    task, *options = sys.argv[1:]
    app(["test", str(Path(__file__).parent / task), *options])
