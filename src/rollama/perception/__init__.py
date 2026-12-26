"""Finding coloured objects on the table in one picture.

The colour says where to look, and the outline says where the object is: a box or a ball that stands
on the table is moved, turned and scaled until its outline would be the one in the picture. Taking
the middle of the coloured patch would be simpler, but it is off by several millimetres, because a
camera sees the side of an object as well as its top.

Something in the air looks exactly like something larger that stands further back. So this can't
tell where an object is that the gripper holds.
"""

import math
from collections.abc import Iterator

import cv2
import numpy as np
from numpy.typing import NDArray

from rollama.objects import BLOCK_LENGTH, SHAPES, Colour, Shape, Thing
from rollama.protocol import Target
from rollama.types import Array, View

# Where one name ends and the next begins, in degrees of hue: there, people change their mind in the
# colour survey of xkcd.com, with 3.4 million answers. Between green and blue, neither name wins.
HUES: dict[Colour, tuple[float, float]] = {
    "red": (343, 371),
    "orange": (11, 44),
    "yellow": (44, 65),
    "green": (65, 163),
    "blue": (183, 259),
    "purple": (259, 303),
}
# Saturation, from 0 to 1. With less, people say pink, brown or tan, or name no colour at all.
PALEST: dict[Colour, float] = {
    "red": 0.6,
    "orange": 0.65,
    "yellow": 0.45,
    "green": 0.35,
    "blue": 0.4,
    "purple": 0.35,
}

# Pixels: how far the best outline may be from the one in the picture, as a root mean square.
CLOSE = 0.3
# The outline of every other shape has to be worse than this by so much, or it could be either.
CLEARLY = 0.6
# Metres. The expected sizes are 15 to 60 mm, and a measured size is never quite right.
SMALLEST, LARGEST = 0.012, 0.07

# A shape looks the same again after this much of a turn. A ball always does, so one try is enough.
SAME_AGAIN: dict[Shape, float] = {"cube": math.pi / 2, "block": math.pi, "ball": math.pi / 6}

# How many points an outline has, and where to look near each: in pixels, from inside to outside.
POINTS = 64
STEP = 0.5
LOOKS = np.arange(-3, 3 + STEP, STEP)
INSIDE, OUTSIDE = LOOKS <= -1.5, LOOKS >= 1.5

# The corners of a box on the table, 1 long, wide and high, and which two each of its edges joins.
CORNERS = np.array([(i & 1, i >> 1 & 1, i >> 2) for i in range(8)]) - (0.5, 0.5, 0)
STARTS, ENDS = np.array([(i, i | bit) for bit in (1, 2, 4) for i in range(8) if not i & bit]).T

# Tiny changes of x, y, turn and size, to see what each of them does to the outline.
TRIES = np.vstack([np.zeros(4), np.diag([1e-5, 1e-5, 1e-4, 1e-5])])
# The largest change at once.
STRIDE = np.array([0.05, 0.05, 0.3, 0.02])


def find(view: View, thing: Thing) -> list[Target]:
    """Everything that matches, nearest the arm first. Whatever isn't clear is left out."""
    found = []
    for rays in _outlines(view, thing.colour):
        fits = {shape: _fit(view, rays, shape) for shape in SHAPES}
        error, (x, y, turn, size) = fits.pop(thing.shape)
        clear = error < CLOSE and all(error < CLEARLY * other for other, _ in fits.values())
        if clear and SMALLEST < size < LARGEST:
            again = SAME_AGAIN[thing.shape]
            found.append(
                Target(
                    colour=thing.colour,
                    shape=thing.shape,
                    position=(x, y, size / 2),
                    size=(size * BLOCK_LENGTH if thing.shape == "block" else size, size, size),
                    turn=0 if thing.shape == "ball" else turn - again * round(turn / again),
                )
            )
    return sorted(found, key=lambda target: math.hypot(*target.position[:2]))


def _outlines(view: View, colour: Colour) -> Iterator[Array]:
    """The outline of every patch of this colour, as directions from the camera.

    The limits in here were chosen with a thousand rendered pictures, and none from a real camera.
    """
    image = view.image.astype(np.float32)
    table = _table(view)
    smooth = cv2.GaussianBlur(image, (0, 0), 0.8)
    hue, saturation, brightness = cv2.split(cv2.cvtColor(smooth, cv2.COLOR_RGB2HSV))
    # As if everything were a little brighter, or noise would give black things a strong colour.
    strong = saturation * brightness / (brightness + 20)
    # Wood is a weak orange, so what counts is also how much the colour differs from the table's.
    other = cv2.cvtColor((smooth + 20) / (table + 20), cv2.COLOR_RGB2HSV)[..., 1]
    # How far each hue is from the middle of the name, either way around the circle of hues.
    low, high = HUES[colour]
    away, most = 180 - abs(180 - abs(hue - (low + high) / 2)), (high - low) / 2
    coloured = (strong > 0.33) & (other > 0.22)
    named = coloured & (away <= most)
    # Noise moves the hue a little. Whether the name is right is settled below, for the whole patch.
    mask = coloured & (away < most + 6)
    contours, _ = cv2.findContours(mask.astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    for contour in contours:
        hull = cv2.convexHull(contour)
        left, top, width, height = cv2.boundingRect(hull)
        if (
            min(left, top) < 2
            or left + width > mask.shape[1] - 2
            or top + height > mask.shape[0] - 2
        ):
            continue  # it goes on beyond the edge of the picture
        area = cv2.contourArea(contour)
        if area < 20 or area < 0.85 * cv2.contourArea(hull):
            continue  # a speck, or something with a dent: partly hidden, or two things at once
        inside = cv2.fillConvexPoly(np.zeros((height, width), np.uint8), hull - (left, top), 1) > 0
        patch = slice(top, top + height), slice(left, left + width)
        # Where one colour fades into another, there is a rim of a third. So the rim isn't enough.
        if (
            named[patch][inside].mean() > 0.5
            and np.percentile(saturation[patch][inside], 75) >= PALEST[colour]
        ):
            rays = _rays(view, _edge(image, table, hull[:, 0].astype(float)))
            if (rays[:, 2] < 0).all():
                yield rays


def _table(view: View) -> NDArray[np.float32]:
    """The table's colour, from the part of it that a small arm can reach."""
    height, width = view.image.shape[:2]
    columns, rows = (grid.ravel() for grid in np.meshgrid(range(0, width, 8), range(0, height, 8)))
    rays = _rays(view, np.column_stack([columns, rows]).astype(float))
    far = view.position[2] / np.maximum(-rays[:, 2], 1e-9)
    x, y = (view.position[:2] + rays[:, :2] * far[:, None]).T
    near = (x > 0.05) & (x < 0.5) & (abs(y) < 0.3)
    if not near.any():
        near[:] = True  # the camera looks somewhere else
    middle: Array = np.median(view.image[rows[near], columns[near]], axis=0)
    return middle.astype(np.float32)


def _rays(view: View, pixels: Array) -> Array:
    """The directions in which these pixels look, in the base frame."""
    lens = view.lens
    matrix = np.array([[lens.fx, 0, lens.cx], [0, lens.fy, lens.cy], [0, 0, 1]])
    straight = cv2.undistortPoints(pixels[:, None], matrix, np.array(lens.distortion))[:, 0]
    rays = np.column_stack([straight, np.ones(len(pixels))]) @ view.rotation.T
    directions: Array = rays / np.linalg.norm(rays, axis=1, keepdims=True)
    return directions


def _edge(image: NDArray[np.float32], table: NDArray[np.float32], hull: Array) -> Array:
    """The outline to a fraction of a pixel: where the colour is halfway from inside to outside."""
    hull = np.vstack([hull, hull[:1]])
    way = np.append(0, np.linalg.norm(np.diff(hull, axis=0), axis=1).cumsum())
    even = np.linspace(0, way[-1], POINTS, endpoint=False)
    points = np.column_stack([np.interp(even, way, hull[:, i]) for i in (0, 1)])
    along = np.roll(points, -2, axis=0) - np.roll(points, 2, axis=0)
    out = np.column_stack([along[:, 1], -along[:, 0]]) / np.linalg.norm(along, axis=1)[:, None]
    spots = (points[:, None] + LOOKS[:, None] * out[:, None]).astype(np.float32)
    colours = cv2.remap(
        image, spots[..., 0], spots[..., 1], cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE
    )
    # A shadow has the table's colour, only darker. So differences in that direction count for less.
    shade = (table + 5) / np.linalg.norm(table + 5)
    colours = colours - 0.7 * (colours @ shade)[..., None] * shade
    outside = colours[:, OUTSIDE].mean(axis=1)[:, None]
    gap = colours[:, INSIDE].mean(axis=1)[:, None] - outside
    share = ((colours - outside) * gap).sum(axis=2) / ((gap**2).sum(axis=2) + 1)
    first = np.maximum((share < 0.5).argmax(axis=1), 1)
    before, after = share[np.arange(POINTS), first - 1], share[np.arange(POINTS), first]
    back = np.clip((0.5 - after) / (before - after + 1e-6), 0, 1)
    edge: Array = points + (LOOKS[first] - STEP * back)[:, None] * out
    return edge


def _fit(view: View, rays: Array, shape: Shape) -> tuple[float, Array]:
    """How far the best outline stays from the rays, in pixels, and its x, y, turn and size."""
    middle = rays.mean(axis=0)
    far = view.position[2] / -middle[2]
    # A first guess: how large something is that looks as large as this and stands there.
    size = np.linalg.norm(rays - middle, axis=1).mean() * far
    size *= {"cube": 1.5, "block": 1.0, "ball": 2.0}[shape]
    x, y, _ = view.position + middle * far * (1 - size / 2 / view.position[2])
    places = np.array([(x, y, turn, size) for turn in np.arange(0, SAME_AGAIN[shape], math.pi / 6)])
    for _ in range(12):
        # Gauss-Newton, from every turn at once.
        miss = _miss(view, rays, shape, places[:, None] + TRIES)
        slope = (miss[:, 1:] - miss[:, :1]) / TRIES[1:].sum(axis=1)[:, None]
        square = slope @ slope.swapaxes(1, 2) + 1e-3 * np.eye(4)
        move = np.linalg.solve(square, slope @ miss[:, 0, :, None])[..., 0]
        places -= np.clip(move, -STRIDE, STRIDE)
        places[:, 3] = np.clip(places[:, 3], 0.004, 0.2)
    miss = _miss(view, rays, shape, places)
    # Each point together with its neighbours, which takes out most of the noise.
    miss = (miss + np.roll(miss, 1, axis=1) + np.roll(miss, -1, axis=1)) / 3
    errors = np.sqrt((miss**2).mean(axis=1))
    best = errors.argmin()
    return errors[best], places[best]


def _miss(view: View, rays: Array, shape: Shape, places: Array) -> Array:
    """How far each ray passes outside the shape, in pixels. Inside, it is negative."""
    x, y, turn, size = (places[..., i, None] for i in range(4))
    outside: Array
    if shape == "ball":
        centre = np.concatenate([x, y, size / 2], axis=-1) - view.position
        far = np.linalg.norm(centre, axis=-1, keepdims=True)
        across = np.arccos(np.minimum(centre / far @ rays.T, 1))
        outside = across - np.arcsin(np.minimum(size / 2 / far, 1))
    else:
        length, width, height = CORNERS.T
        if shape == "block":
            length = length * BLOCK_LENGTH
        corners = np.stack(
            [
                x + size * (np.cos(turn) * length - np.sin(turn) * width),
                y + size * (np.sin(turn) * length + np.cos(turn) * width),
                size * height,
            ],
            axis=-1,
        )
        corners -= view.position
        # Each edge lies in a plane with the camera. If the whole box is on one side of that plane,
        # the edge belongs to the outline.
        planes = np.cross(corners[..., STARTS, :], corners[..., ENDS, :])
        planes /= np.linalg.norm(planes, axis=-1, keepdims=True) + 1e-12
        planes = np.concatenate([planes, -planes], axis=-2)
        beyond = planes @ rays.T
        beyond[(planes @ corners.swapaxes(-1, -2)).max(axis=-1) > 1e-9] = -np.inf
        outside = beyond.max(axis=-2)
    pixels: Array = outside * view.lens.fx
    return pixels
