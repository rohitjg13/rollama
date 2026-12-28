"""A simulated SO-101 whose camera can stand somewhere else than in the training."""

import functools
import math
from collections.abc import Sequence

import mujoco
import numpy as np

from ropaca import frames, library
from ropaca.perception.viewpoint import seen_from
from ropaca.sim import Simulation, scene
from ropaca.types import Array, Lens, View

ARM, CAMERA = "so101", scene.CAMERA + "front"
HEIGHT = 0.0125  # metres above the table, where the corrected picture is exact: half a cube
# From MuJoCo's camera frame, which looks along -z with +y up, to OpenCV's.
TURN = np.diag([1, -1, -1])

type Place = tuple[Lens, Array, Array]


@functools.cache
def training() -> Place:
    """The lens, position and rotation of the camera that made the examples."""
    simulation = Simulation(library.arm(ARM))
    mujoco.mj_forward(simulation.model, simulation.data)
    camera = simulation.data.camera(CAMERA)
    rotation = camera.xmat.reshape(3, 3) @ TURN
    return simulation.cameras["front"].lens, camera.xpos.copy(), rotation


def aimed(position: Array) -> Array:
    """How a camera here is turned that looks at the same point of the table as in the training."""
    _, place, rotation = training()
    ahead = rotation[:, 2]
    ahead = place - ahead * place[2] / ahead[2] - position
    ahead /= np.linalg.norm(ahead)
    right = np.cross(ahead, [0, 0, 1])
    right /= np.linalg.norm(right)
    return np.column_stack([right, np.cross(ahead, right), ahead])


def put(
    simulation: Simulation, move: Sequence[float] = (0, 0, 0), turn: Array | None = None
) -> None:
    """Stand the camera this far away from its place, in metres, aimed at the same point. Then turn
    it on the spot by `turn`, in its own frame."""
    position = training()[1] + move
    rotation = aimed(position) @ (np.eye(3) if turn is None else turn)
    camera = simulation.model.camera(CAMERA)
    camera.pos, camera.quat = position, frames.quaternion(rotation @ TURN)
    mujoco.mj_camlight(simulation.model, simulation.data)


def corrected(view: View, height: float = HEIGHT) -> View:
    return seen_from(view, *training(), height)


def rotation(axis: Sequence[float], degrees: float) -> Array:
    half = math.radians(degrees) / 2
    x, y, z = math.sin(half) * np.array(axis) / np.linalg.norm(axis)
    return frames.matrix((math.cos(half), x, y, z))
