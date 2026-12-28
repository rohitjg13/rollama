"""What a camera would have seen from another place, worked out from the picture that there is.

A learned skill only knows pictures from where the camera stood in its training. With this, the
user's camera may stand a little differently. Only tried in simulation, so untested on hardware.
"""

import itertools

import numpy as np

from ropaca.perception import pictures
from ropaca.types import Array, Lens, View

# Metres. As good as infinitely far away, for what is above the horizon.
FAR = 1000.0


def seen_from(view: View, lens: Lens, position: Array, rotation: Array, height: float) -> View:
    """The same moment, as a camera with this lens would have seen it from this place.

    It is exact for everything `height` metres above the table. What is higher or lower lands beside
    its place, and the further the camera has moved, the more. If it has only turned, all of it is
    exact. Where the camera didn't look, the colour at the edge of its picture goes on.
    """
    places = _places(view, lens, position, rotation, height)
    colours = pictures.sample(view.image.astype(np.float32), places)
    image = colours.round().astype(np.uint8).reshape(lens.height, lens.width, 3)
    return View(image, view.time, lens, position, rotation)


def _places(view: View, lens: Lens, position: Array, rotation: Array, height: float) -> Array:
    """Where the picture shows what each pixel of the other camera would show, row by row."""
    rows, columns = np.divmod(np.arange(lens.height * lens.width), lens.width)
    straight = pictures.straighten(np.column_stack([columns, rows]).astype(float), lens)
    rays = np.column_stack([straight, np.ones(len(straight))]) @ rotation.T
    far = np.minimum((height - position[2]) / np.minimum(rays[:, 2], -1e-9), FAR)
    points = (position + rays * far[:, None] - view.position) @ view.rotation
    seen = points[:, :2] / np.maximum(points[:, 2:], 1e-6)
    # Far outside of its picture, the formula for a lens that bends would lead back into it.
    ends = [(0, size / 2, size - 1) for size in (view.lens.width, view.lens.height)]
    limits = pictures.straighten(np.array(list(itertools.product(*ends))), view.lens)
    return pictures.bend(np.clip(seen, limits.min(axis=0), limits.max(axis=0)), view.lens)
