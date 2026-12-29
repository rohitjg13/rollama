"""The few things that finding objects needs from an image library.

OpenCV does all of this too, but it would be more than half of the whole installation, and on a Mac
its ready-made packages need macOS 15. The tests compare the results with OpenCV's.
"""

import struct
import zlib
from collections.abc import Iterator, Sequence

import numpy as np
from numpy.typing import NDArray

from ropaca.types import Array, Lens

type Picture = NDArray[np.float32]
type Mask = NDArray[np.bool_]


def png(image: NDArray[np.uint8]) -> bytes:
    """A file that every program can open, from height x width x 3."""
    return _head(image) + _chunk(b"IDAT", _pixels(image)) + _chunk(b"IEND")


def clip(frames: Sequence[NDArray[np.uint8]], per_second: int) -> bytes:
    """A PNG that moves, in browsers and on GitHub. It begins again and again.

    Other programs show its first frame. After the first, each frame is only the part that changed.
    """
    chunks = [_head(frames[0]), _chunk(b"acTL", struct.pack(">2I", len(frames), 0))]
    number, before = 0, None
    for left_to_do, frame in zip(reversed(range(len(frames))), frames, strict=True):
        left = top = 0
        part = frame
        if before is not None:
            changed = (frame != before).any(axis=2)
            rows, columns = (np.flatnonzero(changed.any(axis=axis)) for axis in (1, 0))
            if len(rows):
                left, top = int(columns[0]), int(rows[0])
                part = frame[top : rows[-1] + 1, left : columns[-1] + 1]
            else:
                part = frame[:1, :1]
        # The last one stays for two seconds, so that people see how it ended.
        wait = 1 if left_to_do else 2 * per_second
        height, width, _ = part.shape
        place = struct.pack(">5I2H2B", number, width, height, left, top, wait, per_second, 0, 0)
        chunks.append(_chunk(b"fcTL", place))
        if before is None:
            chunks.append(_chunk(b"IDAT", _pixels(part)))
        else:
            number += 1
            chunks.append(_chunk(b"fdAT", struct.pack(">I", number) + _pixels(part)))
        number, before = number + 1, frame
    return b"".join([*chunks, _chunk(b"IEND")])


def _chunk(kind: bytes, data: bytes = b"") -> bytes:
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))


def _head(image: NDArray[np.uint8]) -> bytes:
    height, width, _ = image.shape
    # 8 bits each of red, green and blue.
    size = struct.pack(">2I5B", width, height, 8, 2, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", size)


def _pixels(image: NDArray[np.uint8]) -> bytes:
    rows = np.insert(image.reshape(len(image), -1), 0, 0, axis=1)  # 0: the row is stored as it is
    return zlib.compress(rows.tobytes(), 6)


def blur(planes: Picture) -> Picture:
    """Takes out some of the noise: a Gaussian blur with a standard deviation of 0.8 pixels.

    Here and below, the colours come first: 3 x height x width. That is several times faster.
    """
    weights = np.exp(-(np.arange(4) ** 2) / (2 * 0.8**2))
    weights = (weights / (2 * weights.sum() - 1)).astype(np.float32)
    for _ in range(2):  # along the rows, and then along the columns
        wide = np.pad(planes, ((0, 0), (0, 0), (3, 3)), mode="reflect")
        planes = weights[0] * wide[..., 3:-3]
        for step in (1, 2, 3):
            beside = (
                wide[..., 3 - step : -3 - step] + wide[..., 3 + step : wide.shape[2] - 3 + step]
            )
            planes += weights[step] * beside
        planes = planes.swapaxes(1, 2)
    return planes


def saturation(planes: Picture) -> Picture:
    """From 0 for grey to 1 for the strongest colour there is."""
    red, green, blue = planes
    most = np.maximum(np.maximum(red, green), blue)
    least = np.minimum(np.minimum(red, green), blue)
    strength: Picture = (most - least) / np.maximum(most, 1e-6)
    return strength


def hue(planes: Picture) -> Picture:
    """In degrees: 0 is red, 120 green and 240 blue."""
    red, green, blue = planes
    most = planes.max(axis=0)
    scale = 60 / np.maximum(most - planes.min(axis=0), 1e-6)
    from_green_or_blue = np.where(
        most == green, 120 + (blue - red) * scale, 240 + (red - green) * scale
    )
    angle: Picture = np.where(most == red, (green - blue) * scale, from_green_or_blue) % 360
    return angle


def patches(mask: Mask, smallest: int) -> Iterator[tuple[int, int, Mask]]:
    """Every group of at least so many pixels that touch: its left and top, and which are in it."""
    # A run is a row of neighbours. Those in neighbouring rows that touch belong together.
    steps = np.diff(np.pad(mask, ((0, 0), (1, 1))).astype(np.int8), axis=1)
    rows, starts = np.nonzero(steps == 1)
    _, ends = np.nonzero(steps == -1)
    row = mask.shape[1] + 2
    lows = np.searchsorted(rows * row + ends, (rows - 1) * row + starts)
    highs = np.searchsorted(rows * row + starts, (rows - 1) * row + ends, side="right")
    group = list(range(len(rows)))

    def first(run: int) -> int:
        while group[run] != run:
            group[run] = run = group[group[run]]
        return run

    for run, (low, high) in enumerate(zip(lows.tolist(), highs.tolist(), strict=True)):
        for above in range(low, high):
            group[first(run)] = first(above)
    names = np.array([first(run) for run in range(len(rows))], dtype=int)
    sizes = np.bincount(names, weights=ends - starts)
    for name in np.flatnonzero(sizes >= smallest):
        mine = names == name
        left, top = int(starts[mine].min()), int(rows[mine].min())
        patch = np.zeros((rows[mine].max() - top + 1, ends[mine].max() - left), dtype=bool)
        for y, start, end in zip(rows[mine] - top, starts[mine], ends[mine], strict=True):
            patch[y, start - left : end - left] = True
        yield left, top, patch


def pieces(patch: Mask) -> Iterator[tuple[int, int, Mask]]:
    """The same for the parts of one patch, if it has a waist. Without a waist there are none.

    It loses its rim again and again. If that leaves more than one core, each of them grows until
    they meet. Something without dents never falls apart like this.
    """
    core = patch
    while (thinner := _without_rim(core)).any():
        # The last bits of something round may not touch. So a core has to have a core itself.
        cores = [each for each in patches(core, smallest=5) if _without_rim(each[2]).any()]
        if len(cores) > 1:
            parts = np.zeros((len(cores), *patch.shape), dtype=bool)
            for part, (left, top, each) in zip(parts, cores, strict=True):
                height, width = each.shape
                part[top : top + height, left : left + width] = each
            rest = patch & ~parts.any(axis=0)
            while (with_rim(parts.any(axis=0)) & rest).any():
                for part in parts:
                    part |= with_rim(part) & rest
                    rest &= ~part
            for part in parts:
                for left, top, each in patches(part, smallest=1):
                    for right, down, piece in list(pieces(each)) or [(0, 0, each)]:
                        yield left + right, top + down, piece
            return
        core = thinner


def with_rim(patch: Mask) -> Mask:
    """One pixel more on every side."""
    wide = np.pad(patch, 1)
    outer: Mask = patch | wide[:-2, 1:-1] | wide[2:, 1:-1] | wide[1:-1, :-2] | wide[1:-1, 2:]
    return outer


def _without_rim(patch: Mask) -> Mask:
    wide = np.pad(patch, 1)
    inner: Mask = patch & wide[:-2, 1:-1] & wide[2:, 1:-1] & wide[1:-1, :-2] & wide[1:-1, 2:]
    return inner


def _ends(patch: Mask) -> tuple[NDArray[np.intp], NDArray[np.intp]]:
    """The first and the last pixel in every row."""
    return patch.argmax(axis=1), patch.shape[1] - 1 - patch[:, ::-1].argmax(axis=1)


def area(patch: Mask) -> float:
    """The area within the outline of a patch, so holes count and dents don't."""
    areas = []
    for part in (patch, patch.T):  # a dent in one direction may be a hole in the other
        first, last = _ends(part)
        width = last - first
        areas.append(float((width[1:] + width[:-1]).sum() / 2))
    return min(areas)


def hull(patch: Mask) -> Array:
    """The corners of the smallest shape without dents around a patch, as x and y, in order."""
    first, last = _ends(patch)
    rows = range(len(first))
    points = sorted(
        {*zip(first.tolist(), rows, strict=True), *zip(last.tolist(), rows, strict=True)}
    )

    def half(points: list[tuple[int, int]]) -> list[tuple[int, int]]:
        corners: list[tuple[int, int]] = []
        for x, y in points:
            while len(corners) > 1:
                (ax, ay), (bx, by) = corners[-2:]
                if (bx - ax) * (y - ay) - (by - ay) * (x - ax) > 0:
                    break
                corners.pop()
            corners.append((x, y))
        return corners[:-1]

    return np.array(half(points) + half(points[::-1]), dtype=float)


def hull_area(corners: Array) -> float:
    x, y = corners.T
    return float(x @ np.roll(y, -1) - y @ np.roll(x, -1)) / 2


def within(corners: Array, shape: tuple[int, int]) -> Mask:
    """Which pixels of a picture of this shape lie within a hull, or on its edge."""
    y, x = np.ogrid[: shape[0], : shape[1]]
    inside = np.ones(shape, dtype=bool)
    for (ax, ay), (bx, by) in zip(corners, np.roll(corners, -1, axis=0), strict=True):
        inside &= (bx - ax) * (y - ay) >= (by - ay) * (x - ax)
    return inside


def sample(image: Picture, points: Array) -> Array:
    """The colours at places between pixels. Beyond the edge it is the colour at the edge."""
    height, width = image.shape[:2]
    places = np.clip(points, 0, (width - 1, height - 1))
    left, top = np.moveaxis(np.minimum(places.astype(int), (width - 2, height - 2)), -1, 0)
    right, down = (places[..., i, None] - low[..., None] for i, low in enumerate((left, top)))
    upper = image[top, left] * (1 - right) + image[top, left + 1] * right
    lower = image[top + 1, left] * (1 - right) + image[top + 1, left + 1] * right
    colours: Array = upper * (1 - down) + lower * down
    return colours


def straighten(points: Array, lens: Lens) -> Array:
    """Where these pixels would be 1 m in front of a lens that doesn't bend straight lines."""
    seen: Array = (points - (lens.cx, lens.cy)) / (lens.fx, lens.fy)
    if not any(lens.distortion):
        return seen
    k1, k2, p1, p2, k3 = (*lens.distortion, 0, 0, 0, 0, 0)[:5]
    x, y = seen.T
    for _ in range(10):  # there is no formula for this direction, only for the other one
        far = x * x + y * y
        stretch = 1 + far * (k1 + far * (k2 + far * k3))
        aside = 2 * p1 * x * y + p2 * (far + 2 * x * x)
        down = p1 * (far + 2 * y * y) + 2 * p2 * x * y
        x, y = (seen[:, 0] - aside) / stretch, (seen[:, 1] - down) / stretch
    return np.column_stack([x, y])


def bend(points: Array, lens: Lens) -> Array:
    """The reverse of `straighten`: which pixels show these places 1 m in front of the lens."""
    k1, k2, p1, p2, k3 = (*lens.distortion, 0, 0, 0, 0, 0)[:5]
    x, y = points.T
    far = x * x + y * y
    stretch = 1 + far * (k1 + far * (k2 + far * k3))
    aside = 2 * p1 * x * y + p2 * (far + 2 * x * x)
    down = p1 * (far + 2 * y * y) + 2 * p2 * x * y
    bent = np.column_stack([x * stretch + aside, y * stretch + down])
    pixels: Array = bent * (lens.fx, lens.fy) + (lens.cx, lens.cy)
    return pixels
