"""Finding coloured objects on the table in one picture.

The colour says where to look, and the outline says where the object is: a box or a ball that stands
on the table is moved, turned and scaled until its outline would be the one in the picture. Taking
the middle of the coloured patch would be simpler, but it is off by several millimetres, because a
camera sees the side of an object as well as its top.

Something in the air looks exactly like something larger that stands further back. So this can't
tell where an object is that the gripper holds.
"""

import itertools
import math
from collections.abc import Iterable, Iterator, Sequence

import numpy as np
from numpy.typing import NDArray

from ropaca.objects import SHAPES, SIDES, Colour, Shape, Thing
from ropaca.perception import pictures
from ropaca.protocol import Target, sized
from ropaca.types import Array, View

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
# Pixels: how far one of the patch may be from everything that was recognised in it.
LEFT_OVER = 1.5
# Metres: how much table there has to be between two things that look like one patch.
BETWEEN = 0.006
# How much of the outline has to be seen where something of the same colour hides or touches it.
SHOWN = 0.6
# Metres. The expected sizes are 15 to 60 mm, and a measured size is never quite right.
SMALLEST, LARGEST = 0.012, 0.07

# A shape looks the same again after this much of a turn. A ball always does, so one try is enough.
SAME_AGAIN: dict[Shape, float] = {
    "cube": math.pi / 2,
    "block": math.pi,
    "ball": math.pi / 6,
    "button": math.pi / 6,
}
ROUND = ("ball", "button")

# How many points an outline has, and where to look near each: in pixels, from inside to outside.
POINTS = 64
STEP = 0.5
LOOKS = np.arange(-3, 3 + STEP, STEP)
INSIDE, OUTSIDE = LOOKS <= -1.5, LOOKS >= 1.5


def _prism(sides: int) -> tuple[Array, NDArray[np.intp], NDArray[np.intp]]:
    """The corners of a prism on the table, 1 high, and which two each of its edges joins. It has
    this many sides, and each goes as far in as out from a circle that is 1 wide."""
    around = (np.arange(sides) + 0.5) * math.tau / sides
    radius = 1 / (1 + math.cos(math.pi / sides)) if sides > 4 else math.sqrt(0.5)
    ring = radius * np.column_stack([np.cos(around), np.sin(around)])
    corners = np.array([(x, y, z) for z in (0, 1) for x, y in ring])
    low = np.arange(sides)
    after = (low + 1) % sides
    starts = np.concatenate([low, low + sides, low])
    return corners, starts, np.concatenate([after, after + sides, low + sides])


BOX, DISC = _prism(4), _prism(24)

# Tiny changes of x, y, turn and size, to see what each of them does to the outline.
TRIES = np.vstack([np.zeros(4), np.diag([1e-5, 1e-5, 1e-4, 1e-5])])
# The largest change at once.
STRIDE = np.array([0.05, 0.05, 0.3, 0.02])


def find(view: View, thing: Thing) -> list[Target]:
    """Everything that matches, nearest the arm first. Whatever isn't clear is left out."""
    found: list[Target] = []
    for patch, ways in _outlines(view, thing.colour):
        for outlines in ways:
            things = [_recognise(view, rays, thing.colour) for rays in outlines]
            clear = [each for each in things if each]
            if things and len(clear) == len(things) and _is_that_all(view, patch, clear):
                found += [each for each in clear if each.shape == thing.shape]
                break
    return sorted(found, key=lambda target: math.hypot(*target.position[:2]))


def _recognise(view: View, rays: Array, colour: Colour) -> Target | None:
    """What has this outline, if it is clear."""
    fits = {shape: _fit(view, rays, shape) for shape in SHAPES}
    shape = min(fits, key=lambda shape: fits[shape][0])
    error, (x, y, turn, size) = fits.pop(shape)
    clear = error < CLOSE and all(error < CLEARLY * other for other, _ in fits.values())
    if not (clear and SMALLEST < size < LARGEST):
        return None
    again = SAME_AGAIN[shape]
    return Target(
        colour=colour,
        shape=shape,
        position=(x, y, SIDES[shape][2] * size / 2),
        size=sized(shape, size),
        turn=0 if shape in ROUND else turn - again * round(turn / again),
    )


def _is_that_all(view: View, patch: Array, things: Sequence[Target]) -> bool:
    """Whether these things are the whole patch, with some table between them.

    A single one with a notch or with a cable in front of it can also fall into parts that look like
    things. But then these would touch, or some of the patch would belong to none of them. Nor would
    there be any table between two if one stands on the other.
    """
    if len(things) == 1:
        return True
    outside = [
        _miss(view, patch, each.shape, np.array([*each.position[:2], each.turn, each.size[1]]))
        for each in things
    ]
    return bool(np.min(outside, axis=0).max() < LEFT_OVER) and all(
        _gap(a, b) > BETWEEN for a, b in itertools.combinations(things, 2)
    )


def _gap(a: Target, b: Target) -> float:
    """At least so many metres are between two things on the table. If they touch, it is 0."""

    def half(thing: Target, angle: float) -> float:
        """How far it goes from its middle in this direction."""
        length, width, _ = thing.size
        if thing.shape in ROUND:
            return width / 2
        away = angle - thing.turn
        return (length * abs(math.cos(away)) + width * abs(math.sin(away))) / 2

    x, y = b.position[0] - a.position[0], b.position[1] - a.position[1]
    angles = [math.atan2(y, x), a.turn, a.turn + math.pi / 2, b.turn, b.turn + math.pi / 2]
    return max(
        abs(x * math.cos(angle) + y * math.sin(angle)) - half(a, angle) - half(b, angle)
        for angle in angles
    )


def _outlines(view: View, colour: Colour) -> Iterator[tuple[Array, Iterator[list[Array]]]]:
    """Every patch of this colour, and its outline. All of it as directions from the camera.

    If it has a waist, there is a second way to see it: as several things that touch in the picture.

    The limits in here were chosen with a thousand rendered pictures, and none from a real camera.
    """
    image = view.image.astype(np.float32)
    table = _table(view)
    smooth = pictures.blur(np.ascontiguousarray(image.transpose(2, 0, 1)))
    saturation, brightness = pictures.saturation(smooth), np.maximum.reduce(smooth)
    # As if everything were a little brighter, or noise would give black things a strong colour.
    strong = saturation * brightness / (brightness + 20)
    # Wood is a weak orange, so what counts is also how much the colour differs from the table's.
    other = pictures.saturation((smooth + 20) / (table[:, None, None] + 20))
    coloured = (strong > 0.33) & (other > 0.22)
    # How far each hue is from the middle of the name, either way around the circle of hues.
    low, high = HUES[colour]
    away, most = np.full(coloured.shape, 180, np.float32), (high - low) / 2
    away[coloured] -= abs(180 - abs(pictures.hue(smooth[:, coloured]) - (low + high) / 2))
    named = coloured & (away <= most)
    # Noise moves the hue a little. Whether the name is right is settled below, for the whole patch.
    mask = coloured & (away < most + 6)

    def outline(left: int, top: int, patch: pictures.Mask) -> Array | None:
        area, hull = pictures.area(patch), pictures.hull(patch)
        if area < 20 or area < 0.85 * pictures.hull_area(hull):
            return None  # a speck, or something with a dent: partly hidden, or two things at once
        inside = pictures.within(hull, patch.shape)
        height, width = patch.shape
        here = slice(top, top + height), slice(left, left + width)
        # Where one colour fades into another, there is a rim of a third. So the rim isn't enough.
        if (
            named[here][inside].mean() <= 0.5
            or np.percentile(saturation[here][inside], 75) < PALEST[colour]
        ):
            return None
        beside = mask.copy()
        beside[here] &= ~patch
        rays = _rays(view, _edge(image, table, hull + np.array([left, top]), beside))
        return rays if len(rays) > SHOWN * POINTS and (rays[:, 2] < 0).all() else None

    def outlines(
        left: int, top: int, parts: Iterable[tuple[int, int, pictures.Mask]]
    ) -> list[Array]:
        """Of all these parts, or of none if one of them isn't clear."""
        found = [outline(left + x, top + y, each) for x, y, each in parts if each.sum() >= 20]
        clear = [rays for rays in found if rays is not None]
        return clear if len(clear) == len(found) else []

    # What is only a pixel or two apart also belongs together. It may be one thing with a cable in
    # front of it, or two things that are so close that one of them blurs the outline of the other.
    for left, top, patch in pictures.patches(pictures.with_rim(mask), smallest=20):
        height, width = patch.shape
        if 0 in (left, top) or left + width == mask.shape[1] or top + height == mask.shape[0]:
            continue  # it goes on beyond the edge of the picture
        left, top = left + 1, top + 1
        patch = mask[top : top + height - 2, left : left + width - 2] & patch[1:-1, 1:-1]
        rows, columns = np.nonzero(patch)
        everything = _rays(view, np.column_stack([columns + left, rows + top]).astype(float))
        whole = [(0, 0, patch)]
        yield everything, (outlines(left, top, way) for way in (whole, pictures.pieces(patch)))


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
    straight = pictures.straighten(pixels, view.lens)
    rays = np.column_stack([straight, np.ones(len(pixels))]) @ view.rotation.T
    directions: Array = rays / np.linalg.norm(rays, axis=1, keepdims=True)
    return directions


def _edge(
    image: NDArray[np.float32], table: NDArray[np.float32], hull: Array, beside: pictures.Mask
) -> Array:
    """The outline to a fraction of a pixel: where the colour is halfway from inside to outside.

    Where something of the same colour is beside it, nobody knows where the one ends and the other
    begins. So the outline has a gap there.
    """
    hull = np.vstack([hull, hull[:1]])
    way = np.append(0, np.linalg.norm(np.diff(hull, axis=0), axis=1).cumsum())
    even = np.linspace(0, way[-1], POINTS, endpoint=False)
    points = np.column_stack([np.interp(even, way, hull[:, i]) for i in (0, 1)])
    along = np.roll(points, -2, axis=0) - np.roll(points, 2, axis=0)
    out = np.column_stack([along[:, 1], -along[:, 0]]) / np.linalg.norm(along, axis=1)[:, None]
    places = points[:, None] + LOOKS[:, None] * out[:, None]
    x, y = np.moveaxis(places[:, OUTSIDE].round().astype(int), -1, 0)
    height, width = beside.shape
    alone = ~beside[np.clip(y, 0, height - 1), np.clip(x, 0, width - 1)].any(axis=1)
    colours = pictures.sample(image, places)
    # A shadow has the table's colour, only darker. So differences in that direction count for less.
    shade = (table + 5) / np.linalg.norm(table + 5)
    colours = colours - 0.7 * (colours @ shade)[..., None] * shade
    outside = colours[:, OUTSIDE].mean(axis=1)[:, None]
    gap = colours[:, INSIDE].mean(axis=1)[:, None] - outside
    share = ((colours - outside) * gap).sum(axis=2) / ((gap**2).sum(axis=2) + 1)
    first = np.maximum((share < 0.5).argmax(axis=1), 1)
    before, after = share[np.arange(POINTS), first - 1], share[np.arange(POINTS), first]
    back = np.clip((0.5 - after) / (before - after + 1e-6), 0, 1)
    edge: Array = (points + (LOOKS[first] - STEP * back)[:, None] * out)[alone]
    return edge


def _fit(view: View, rays: Array, shape: Shape) -> tuple[float, Array]:
    """How far the best outline stays from the rays, in pixels, and its x, y, turn and size."""
    middle = rays.mean(axis=0)
    far = view.position[2] / -middle[2]
    # A first guess: how large something is that looks as large as this and stands there.
    size = np.linalg.norm(rays - middle, axis=1).mean() * far
    size *= {"cube": 1.5, "block": 1.0, "ball": 2.0, "button": 2.0}[shape]
    x, y, _ = view.position + middle * far * (1 - SIDES[shape][2] * size / 2 / view.position[2])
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
        ideal, starts, ends = DISC if shape == "button" else BOX
        length, width, height = (ideal * SIDES[shape]).T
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
        planes = np.cross(corners[..., starts, :], corners[..., ends, :])
        planes /= np.linalg.norm(planes, axis=-1, keepdims=True) + 1e-12
        planes = np.concatenate([planes, -planes], axis=-2)
        beyond = planes @ rays.T
        beyond[(planes @ corners.swapaxes(-1, -2)).max(axis=-1) > 1e-9] = -np.inf
        outside = beyond.max(axis=-2)
    pixels: Array = outside * view.lens.fx
    return pixels
