"""Whether the network's picture in experiments/any-picture is the same for every arm and camera."""

import importlib
import sys
from collections.abc import Sequence
from dataclasses import replace
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from numpy.typing import NDArray

from ropaca.cameras import Image
from ropaca.perception.standard import HIGH, WIDE, Memory, picture
from ropaca.perception.viewpoint import seen_from
from ropaca.types import Array, View

HERE = Path(__file__).parents[1] / "experiments/any-picture"

pytestmark = pytest.mark.rendering


@pytest.fixture(scope="module")
def experiment() -> Any:
    sys.path.insert(0, str(HERE))
    return importlib.import_module("sheet")


def pictured(
    experiment: Any, arm: str, move: Sequence[float] = (0, 0, 0), turned: float = 0
) -> tuple[View, Image]:
    """What the camera sees from there, and what the network gets."""
    simulation = experiment.stage(arm)
    try:
        experiment.stand.put(simulation, move, experiment.stand.rotation((1, 1, 0), turned))
        view = simulation.cameras["front"].take()
        return view, experiment.examples.seen(arm, simulation, view)
    finally:
        simulation.disconnect()


def different(one: Image, other: Image) -> float:
    """The part of the pixels that anyone could tell apart."""
    return float((abs(one.astype(int) - other).max(axis=2) > 40).mean())


def middle(image: Image, colour: int) -> Array:
    others = [i for i in range(3) if i != colour]
    strong = image[..., colour] > 1.5 * image[..., others].max(axis=2).astype(float)
    found: Array = np.argwhere(strong).mean(axis=0)
    return found


def test_two_arms_give_the_same_picture(experiment: Any) -> None:
    seen, pictures = zip(
        *(pictured(experiment, arm) for arm in ("so101", "panda", "gen3lite")), strict=True
    )
    for before, after in ((seen[0], seen[1]), (seen[1], seen[2])):
        assert different(before.image, after.image) > 0.05
    assert different(pictures[0], pictures[1]) < 0.003
    assert different(pictures[1], pictures[2]) < 0.003


@pytest.mark.parametrize(
    ("move", "turned"), [((0.05, 0.1, 0), 5), ((0, 0, 0.3), -5), ((0.1, -0.2, 0.1), 3)]
)
def test_a_moved_camera_gives_the_same_picture(
    experiment: Any, move: tuple[float, float, float], turned: float
) -> None:
    before, usual = pictured(experiment, "rx200")
    after, moved = pictured(experiment, "rx200", move, turned)
    assert different(before.image, after.image) > 0.05
    assert different(usual, moved) < 0.02  # the cubes lean, and an edge of the table is elsewhere
    for colour in (1, 2):  # the red cube may be behind the hand
        assert np.linalg.norm(middle(usual, colour) - middle(moved, colour)) < 3


def test_a_lens_that_bends_changes_nothing(experiment: Any) -> None:
    """The arm is found with an ideal lens, and has to be hidden where the real one shows it."""
    view, usual = pictured(experiment, "so101")
    robot = experiment.hand._arm("so101")
    bent = replace(view.lens, distortion=(-0.15, 0.02), cx=view.lens.cx + 12)
    there = seen_from(view, bent, view.position, view.rotation, 0)
    simulation = experiment.stage("so101")
    joints = simulation.read().joints
    simulation.disconnect()
    found = picture(there, experiment.hand.AREA, robot, joints, experiment.THERE)
    assert different(view.image, there.image) > 0.05
    assert different(usual, found) < 0.01


def test_the_hand_is_drawn_where_the_numbers_say(experiment: Any) -> None:
    """Dark lines, and nothing else is as dark. The cross is on the table, below the hand."""
    _, image = pictured(experiment, "wx250s")
    lens, position, rotation = experiment.stand.training()
    x, y, z = rotation.T @ (np.array([*experiment.THERE[:2], 0]) - position)
    row, column = (lens.fy * y / z + lens.cy) / 2, (lens.fx * x / z + lens.cx) / 2
    assert image[round(row), round(column)].max() < 60
    rows, columns = np.nonzero(image.max(axis=2) < 60)
    assert len(rows) > 50
    assert np.hypot(rows - row, columns - column).max() < 45


def test_what_the_hand_took_away_is_forgotten_and_the_rest_is_not() -> None:
    """The arm hides two things, and then takes one of them with it."""
    memory, everything = Memory(), np.ones((HIGH, WIDE), dtype=np.bool_)
    table, taken, other = np.full((HIGH, WIDE, 3), 200.0), np.s_[50:60, 50:60], np.s_[90:99, 90:99]
    near, hidden = np.zeros((2, HIGH, WIDE), dtype=np.bool_)
    table[taken], table[other] = 10, 20
    near[45:65, 45:65] = hidden[taken] = hidden[other] = True

    def seen(gripper: float, near: NDArray[np.bool_], *, hides: bool = True) -> Array:
        clear = everything & ~hidden if hides else everything.copy()
        colours = np.where(clear[..., None], table, 0)
        memory.add(colours, clear, near, gripper)
        return np.where(clear[..., None], colours, -1)

    seen(1, near, hides=False)
    assert (seen(1, near) == table).all()
    for _ in range(2):  # it closes, and then it holds something
        now = seen(0.3, near)
        assert (now[taken] == -1).all()
        assert (now[other] == 20).all()
    # Later the hand is above the other one. That stays remembered, as it was before.
    assert (seen(0.3, hidden)[other] == 20).all()
