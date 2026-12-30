"""Draws the README's picture: what the camera sees and what the network gets, for five arms and
three places of the camera.

    uv run --group media python experiments/any-picture/sheet.py experiments/any-picture/sheet.jpg
"""

import math
import sys

import examples  # first, because it says where the other experiments are
import mujoco
import numpy as np

from ropaca.objects import Colour
from ropaca.protocol import SceneObject
from ropaca.sim import Simulation

import hand  # isort: skip
import stand  # isort: skip

ARMS = ("so101", "rx200", "wx250s", "panda", "gen3lite")
# Metres away from the arm, to its left and up, and degrees.
PLACES = [((0, 0, 0), 0), ((0.05, 0.18, -0.05), 5), ((-0.2, -0.2, 0.1), -5)]
# Where the hand is: 7 cm above the table, turned by 0.3 radians and nearly open.
THERE = (0.22, 0.06, 0.07, math.cos(4 * 0.3), math.sin(4 * 0.3), 0.8)
CUBES: dict[Colour, tuple[float, float]] = {
    "red": (0.22, 0.06),
    "blue": (0.27, -0.08),
    "green": (0.18, -0.12),
}


def stage(arm: str) -> Simulation:
    """The same table and light for every arm, with its hand in the same place."""
    robot, joints = hand._arm(arm), hand._arm(arm).home
    things = [
        SceneObject(
            name=colour,
            colour=colour,
            shape="cube",
            size=(0.025,) * 3,
            position=(x, y, 0.0125),
            turn=0.3,
        )
        for colour, (x, y) in CUBES.items()
    ]
    simulation = hand.on_stage(robot, things, seed=3)
    simulation.connect()
    for _ in range(12):
        joints = examples._hand(arm).joints(THERE, joints)
    for number, place in enumerate(robot.qpos(joints, THERE[-1])):
        simulation.data.joint(robot.model.joint(number).name).qpos = place
    mujoco.mj_forward(simulation.model, simulation.data)
    return simulation


def main() -> None:
    from PIL import Image  # not at the top, because the tests use the rest without it

    rows = []
    for arm in ARMS:
        simulation, row = stage(arm), []
        for move, turned in PLACES:
            stand.put(simulation, move, stand.rotation((1, 1, 0), turned))
            view = simulation.cameras["front"].take()
            row += [hand.shrunk(view.image), examples.seen(arm, simulation, view)]
        rows.append(np.hstack(row))
        simulation.disconnect()
    Image.fromarray(np.vstack(rows)).save(sys.argv[1], quality=85)


if __name__ == "__main__":
    main()
