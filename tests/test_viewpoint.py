"""Whether a picture is turned into the one that another camera would have made."""

from dataclasses import replace

import cv2
import mujoco
import numpy as np
import pytest

from ropaca import frames, library
from ropaca.cameras import Image
from ropaca.perception import pictures
from ropaca.perception.viewpoint import seen_from
from ropaca.protocol import SceneObject
from ropaca.sim import Simulation
from ropaca.types import Array, Lens, View

HALF = 0.0125  # metres: the middle of a cube
BENT = (-0.3, 0.1, 0.001, -0.001, 0.02)
LENS = Lens(320, 240, 290, 285, 161, 118, BENT)
OTHER = Lens(400, 300, 350, 352, 197, 152, (0.12, -0.05, -0.001, 0.002))


def looking(x: float, y: float, z: float, roll: float = 0) -> tuple[Array, Array]:
    """A camera here that looks at the middle of the table."""
    place = np.array([x, y, z])
    ahead = np.array([0.25, 0, 0]) - place
    ahead /= np.linalg.norm(ahead)
    right = np.cross(ahead, [0, 0, 1])
    right /= np.linalg.norm(right)
    turn = frames.matrix(frames.from_rpy(0, 0, roll))
    return place, np.column_stack([right, np.cross(ahead, right), ahead]) @ turn


def pixel(point: Array, lens: Lens, position: Array, rotation: Array) -> Array:
    """Where a camera sees a point, from OpenCV."""
    matrix = np.array([[lens.fx, 0, lens.cx], [0, lens.fy, lens.cy], [0, 0, 1]])
    turn, _ = cv2.Rodrigues(rotation.T)
    move = -rotation.T @ position
    found = cv2.projectPoints(point[None], turn, move, matrix, np.array(lens.distortion))[0]
    return np.array(found, dtype=float).reshape(2)


def spot(at: Array, lens: Lens) -> Image:
    """A picture with a soft white spot."""
    y, x = np.mgrid[: lens.height, : lens.width]
    light = 255 * np.exp(-((x - at[0]) ** 2 + (y - at[1]) ** 2) / (2 * 4.0**2))
    picture: Image = np.repeat(light[..., None], 3, axis=2).round().astype(np.uint8)
    return picture


def middle(image: Image) -> Array:
    light = image[..., 0].astype(float)
    y, x = np.mgrid[: image.shape[0], : image.shape[1]]
    found: Array = np.array([(light * x).sum(), (light * y).sum()]) / light.sum()
    return found


@pytest.mark.parametrize("point", [(0.2, 0.1), (0.3, -0.12), (0.25, 0.0)])
def test_what_lies_in_the_plane_lands_exactly_where_it_would_be(point: tuple[float, float]) -> None:
    here, there = looking(0.7, 0.2, 0.45, 0.1), looking(0.72, 0, 0.57)
    on_it = np.array([*point, HALF])
    view = View(spot(pixel(on_it, OTHER, *here), OTHER), 3.5, OTHER, *here)
    found = seen_from(view, LENS, *there, HALF)
    assert found.image.shape == (240, 320, 3)
    assert (found.time, found.lens) == (3.5, LENS)
    assert middle(found.image) == pytest.approx(pixel(on_it, LENS, *there), abs=0.1)
    # And what is higher doesn't.
    above = np.array([*point, 0.10])
    view = replace(view, image=spot(pixel(above, OTHER, *here), OTHER))
    miss = middle(seen_from(view, LENS, *there, HALF).image) - pixel(above, LENS, *there)
    assert np.linalg.norm(miss) > 5


def test_a_camera_that_has_only_turned_is_right_at_any_height() -> None:
    place, rotation = looking(0.72, 0, 0.57)
    turned = rotation @ frames.matrix(frames.from_rpy(0.08, -0.1, 0.15))
    for height in (0, 0.1, 0.3):
        point = np.array([0.22, 0.05, height])
        view = View(spot(pixel(point, OTHER, place, turned), OTHER), 0, OTHER, place, turned)
        found = seen_from(view, LENS, place, rotation, HALF)
        assert middle(found.image) == pytest.approx(pixel(point, LENS, place, rotation), abs=0.1)


@pytest.mark.parametrize("lens", [LENS, replace(LENS, distortion=())])
@pytest.mark.parametrize("up", [0, 0.6])  # down at the table, and above the horizon
def test_a_camera_that_has_not_moved_keeps_its_picture(lens: Lens, up: float) -> None:
    place, rotation = looking(0.72, 0, 0.57)
    rotation = rotation @ frames.matrix(frames.from_rpy(up, 0, 0))
    image = np.random.default_rng(0).integers(0, 256, (240, 320, 3), np.uint8)
    view = View(image, 0, lens, place, rotation)
    assert (seen_from(view, lens, place, rotation, HALF).image == image).all()


def test_where_it_did_not_look_the_edge_goes_on() -> None:
    """A lens that bends a lot must not bring back things from inside the picture there, and what
    is above the horizon must not come from behind the camera."""
    image = np.full((240, 320, 3), 200, np.uint8)
    image[20:-20, 20:-20] = 0
    lens = replace(LENS, distortion=(-0.35,))
    low, flat = looking(0.72, 0, 0.3)
    up = flat @ frames.matrix(frames.from_rpy(0.6, 0, 0))
    wide = Lens(320, 240, 60, 60, 159.5, 119.5)
    seen = seen_from(View(image, 0, lens, low, flat), wide, low, up, HALF).image
    dark = seen[..., 0] < 100
    assert 0 < dark.sum() < 0.1 * dark.size
    assert len(list(pictures.patches(dark, 1))) == 1
    assert (seen[[0, -1]] == 200).all()
    assert (seen[:, [0, -1]] == 200).all()


@pytest.mark.rendering
def test_a_cube_in_the_simulator_is_where_a_camera_in_the_old_place_sees_it() -> None:
    cube = SceneObject(
        name="cube", colour="red", shape="cube", size=(0.025,) * 3, position=(0.22, 0.1, HALF)
    )
    simulation = Simulation(library.arm("so101"), [cube])
    simulation.connect()
    camera, eye = simulation.model.camera("camera/front"), simulation.cameras["front"]
    eye._moved, eye._turned = np.zeros(3), np.eye(3)  # a perfect calibration

    def red(image: Image) -> Array:
        r, g, b = np.moveaxis(image.astype(int), -1, 0)
        found: Array = np.argwhere((r > 2 * g) & (r > 2 * b)).mean(axis=0)
        return found

    try:
        before = eye.take()
        camera.pos += (-0.05, 0.08, 0.03)
        mujoco.mj_forward(simulation.model, simulation.data)
        after = eye.take()
    finally:
        simulation.disconnect()
    assert np.linalg.norm(red(after.image) - red(before.image)) > 40
    found = seen_from(after, before.lens, before.position, before.rotation, HALF)
    assert red(found.image) == pytest.approx(red(before.image), abs=1.5)
