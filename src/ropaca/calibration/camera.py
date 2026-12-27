"""How a camera sees, and where it stands. From pictures of the printed sheet."""

import math
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import numpy as np

from ropaca import frames
from ropaca.calibration import NotGoodEnough
from ropaca.calibration.sheet import CORNERS, POINTS, SQUARE, Seen, pairs, see
from ropaca.calibration.touch import Touched
from ropaca.cameras import opencv
from ropaca.own import CameraPlace
from ropaca.perception import pictures
from ropaca.types import Array, Lens, View

# Pictures of the sheet: with fewer there is no result, and more than this change little.
FEWEST, ENOUGH = 8, 12

# In pixels of a picture that is 640 wide. With more pixels, a camera isn't as much sharper.
BLURRED = 4.0
MOVED = 1.0
SMALL = 14.0  # the side of a square

# How far apart two poses of the sheet are, in radians, and as a part of the picture's width.
TILTED, SHIFTED = math.radians(14), 0.25
# By how much the angles from which the camera has seen the sheet have to differ.
VARIED = math.radians(30)

# Above these, something is wrong: pixels as above, millimetres, and an angle above the table.
BENT, UNEVEN, LOW = 1.0, 2.0, math.radians(20)


@dataclass(frozen=True)
class FoundLens:
    lens: Lens
    error_px: float  # how far the corners are from where this lens puts them, as a root mean square
    focal_error: float  # how uncertain the focal length is, as a part of it


@dataclass(frozen=True)
class Place:
    """Of a camera, in the frame of the sheet."""

    position: Array
    rotation: Array  # 3x3, from the camera's frame
    error_mm: float  # how far the corners are from where this place puts them on the sheet


def advice(seen: Seen | None, before: Seen | None, kept: Sequence[Seen]) -> str | None:
    """What to do so that the next picture is worth keeping. None if this one is.

    `before` is what was seen in the picture before this one. A webcam reads its picture row by row,
    so a sheet that moves looks bent, even if the picture is sharp.
    """
    if seen is None:
        return "The camera doesn't see the sheet."
    scale = seen.width / 640
    if _square(seen) < SMALL * scale:
        return "Bring the sheet closer to the camera."
    if before is None or _moved(seen, before) > MOVED * scale:
        return "Hold it still."
    if seen.blur > BLURRED * scale:
        return (
            "The picture isn't sharp. Hold it still, a little further away, or switch on a light."
        )
    if len(seen.corners) < CORNERS / 2:
        return "Show more of the sheet."
    here = _guess(seen)
    for other in map(_guess, kept):
        turned = math.acos(np.clip((np.trace(here[1].T @ other[1]) - 1) / 2, -1, 1))
        if turned < TILTED and np.linalg.norm(here[0] - other[0]) < SHIFTED:
            return "That one is done. Tilt the sheet another way, or hold it somewhere else."
    return None


def lens(kept: Sequence[Seen]) -> FoundLens:
    """Raises NotGoodEnough."""
    if len(kept) < FEWEST:
        raise NotGoodEnough(
            f"There are only {len(kept)} good pictures of the sheet, and it takes {FEWEST}. "
            "Take some more."
        )
    # The way out of the paper. Without enough different ones, a sheet that is large and far away
    # looks the same as one that is small and near.
    out = np.array([_guess(seen)[1][2] for seen in kept])
    if (out @ out.T).min() > math.cos(VARIED):
        raise NotGoodEnough(
            "All pictures show the sheet from nearly the same angle. Take some more, and tilt the "
            "sheet to the left, to the right, up and down."
        )
    cv2 = opencv()
    width, height = kept[0].width, kept[0].height
    error, matrix, bends, _, _, spread, _, _ = cv2.calibrateCameraExtended(
        [_flat(seen.corners) for seen in kept],
        [seen.pixels.astype(np.float32) for seen in kept],
        (width, height),
        None,
        None,
        # So few pictures don't show k3. Without the second one, the result isn't quite repeatable.
        flags=cv2.CALIB_FIX_K3 | cv2.CALIB_DISABLE_SCHUR_COMPLEMENT,
    )
    if error > BENT * width / 640:
        raise NotGoodEnough(
            f"The pictures don't fit together: the corners of the squares are {error:.1f} pixels "
            "off. Was the sheet bent? Hold it flat against a book, and take all of them again."
        )
    fx, fy, cx, cy = matrix[[0, 1, 0, 1], [0, 1, 2, 2]].tolist()
    found = Lens(width, height, fx, fy, cx, cy, tuple(bends.ravel()[:5].tolist()))
    return FoundLens(found, error, float(spread[:2].max()) / fx)


def place(seen: Seen | None, lens: Lens) -> Place:
    """Where the camera is, from one picture of the sheet on the table. Raises NotGoodEnough."""
    if seen is None:
        raise NotGoodEnough("The camera doesn't see the sheet.")
    if (seen.width, seen.height) != (lens.width, lens.height):
        raise NotGoodEnough(
            f"This picture has {seen.width} x {seen.height} pixels, and those for the lens had "
            f"{lens.width} x {lens.height}. Use the same size for both."
        )
    if len(seen.corners) < 0.6 * CORNERS:
        raise NotGoodEnough(
            "The camera sees only a part of the sheet. Take away what is in front of it, or move "
            "the sheet or the camera."
        )
    if _square(seen) < SMALL * seen.width / 640:
        raise NotGoodEnough("The sheet is too small in the picture. Put the camera closer to it.")
    position, rotation = _pose(seen, lens)
    if position[2] < math.sin(LOW) * np.linalg.norm(position):
        raise NotGoodEnough("The camera looks along the table. Put it higher up, looking down.")
    off = on_table(seen.pixels, lens, position, rotation) - seen.corners
    error = 1000 * float(np.sqrt((off**2).sum(axis=1).mean()))
    if error > UNEVEN:
        raise NotGoodEnough(
            f"The corners of the squares are {error:.1f} mm away from where they should be. Tape "
            "the sheet flat to the table. If that doesn't help, start again with the lens."
        )
    return Place(position, rotation, error)


def in_base(lens: Lens, place: Place, touched: Touched) -> CameraPlace:
    """The result, as it is saved. Until the check, its error is that of the worst touch.

    The sheet lies on the table, so its height is 0, whatever the touches say.
    """
    turn = frames.matrix(frames.from_rpy(0, 0, touched.turn))
    x, y, z = turn @ place.position + [*touched.position, 0]
    return CameraPlace(
        made=datetime.now(UTC),
        width=lens.width,
        height=lens.height,
        focal_px=(lens.fx, lens.fy),
        centre_px=(lens.cx, lens.cy),
        distortion=list(lens.distortion),
        position_mm=(1000 * x, 1000 * y, 1000 * z),
        rotation=frames.quaternion(turn @ place.rotation),
        error_mm=max(0.1, *touched.errors_mm.values()),
    )


def locate(view: View, letter: str) -> Array:
    """Where a point of the sheet is on the table, in the base frame: x and y. The sheet may have
    been moved since the calibration, and that makes it a better check. Raises NotGoodEnough."""
    seen = see(view.image)
    if seen is None:
        raise NotGoodEnough("The camera doesn't see the sheet.")
    there = on_table(seen.pixels, view.lens, view.position, view.rotation)
    ones = np.ones((len(there), 1))
    moves = np.linalg.lstsq(np.hstack([seen.corners, ones]), there)[0]
    point: Array = np.array([*POINTS[letter], 1]) @ moves
    return point


def on_table(pixels: Array, lens: Lens, position: Array, rotation: Array) -> Array:
    """Where these pixels show the table, or the sheet: the plane with height 0."""
    rays = np.column_stack([pictures.straighten(pixels, lens), np.ones(len(pixels))]) @ rotation.T
    places: Array = position[:2] - rays[:, :2] * (position[2] / rays[:, 2:])
    return places


def _flat(corners: Array) -> Any:
    return np.column_stack([corners, np.zeros(len(corners))]).astype(np.float32)


def _pose(seen: Seen, lens: Lens) -> tuple[Array, Array]:
    """The camera's position and rotation in the frame of the sheet."""
    cv2 = opencv()
    matrix = np.array([[lens.fx, 0, lens.cx], [0, lens.fy, lens.cy], [0, 0, 1]])
    bends = np.array(lens.distortion)
    _, turn, shift = cv2.solvePnP(
        _flat(seen.corners), seen.pixels, matrix, bends, flags=cv2.SOLVEPNP_IPPE
    )
    turn, shift = cv2.solvePnPRefineLM(_flat(seen.corners), seen.pixels, matrix, bends, turn, shift)
    rotation = cv2.Rodrigues(turn)[0].T
    return -rotation @ shift[:, 0], rotation


def _guess(seen: Seen) -> tuple[Array, Array]:
    """Where the sheet is before the camera's direction, for an ordinary webcam."""
    width, height, focal = seen.width, seen.height, 0.85 * seen.width
    lens = Lens(width, height, focal, focal, (width - 1) / 2, (height - 1) / 2)
    position, rotation = _pose(seen, lens)
    there = -rotation.T @ position
    return there / there[2], rotation


def _square(seen: Seen) -> float:
    """How large the side of a square is in the middle of the sheet, in pixels."""
    pixels = np.linalg.norm(seen.pixels[:, None] - seen.pixels, axis=2)
    metres = np.linalg.norm(seen.corners[:, None] - seen.corners, axis=2)
    return float(np.median(pixels[metres > 0] / metres[metres > 0])) * SQUARE


def _moved(seen: Seen, before: Seen) -> float:
    here, there = pairs(seen.corners, before.corners)
    if not len(here):
        return math.inf
    return float(np.linalg.norm(seen.pixels[here] - before.pixels[there], axis=1).max())
