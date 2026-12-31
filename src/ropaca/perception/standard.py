"""The picture that a network gets if it knows no arm: always the same part of the table, seen from
the same place, with the same hand drawn over it. It doesn't matter which arm there is, and where
its camera stands.

It is made from the camera's picture, the calibration and the model of the arm. Whoever makes
examples for such a network has to make them with this, too. Only tried in simulation, so untested
on hardware.
"""

import functools
import itertools
import math
from collections.abc import Sequence
from dataclasses import replace

import mujoco
import numpy as np
from numpy.typing import NDArray

from ropaca import frames
from ropaca.perception import pictures, viewpoint
from ropaca.robot import Robot
from ropaca.schemas.skill import Area
from ropaca.sim import renderer_for, scene
from ropaca.types import Array, Lens, View

type Picture = NDArray[np.uint8]

WIDE, HIGH = 320, 240
# Metres above the table, where everything is in its right place: half a cube.
HEIGHT = 0.0125
# How many times wider the arm is looked for than the camera sees, for lenses that bend.
WIDER = 4 / 3
MORE = 2  # pixels of that wider view that are hidden around the arm
BESIDE = 25  # pixels on each side that say what is behind the arm. A cube is less than half of it
# How far a colour may be from that of a darker table, as a part of it. Below the first it is a
# shadow, and above the second it isn't.
SHADOW, COLOURED = 0.028, 0.036
# The part of the picture that the camera has to see. It is a guess. In simulation, a camera that
# has moved by 30 cm still sees four fifths.
ENOUGH = 0.5

# Metres: how long the drawn fingers are, how far apart when open, and the cross on the table.
FINGER, OPEN, CROSS = 0.04, 0.07, 0.02
THICK = 1.4  # pixels
NEAR = 0.035  # metres around the middle of the hand, where what it holds can be
STILL_OPEN = 0.9  # of the hand's opening. Below that, it is closing around something


class Memory:
    """What was last seen in each place, for the places that the arm hides now. Make a new one for
    each run.

    Things on the table don't move, except for what the hand holds. So once it closes, what is near
    it gets forgotten, and isn't remembered until it opens again.
    """

    def __init__(self) -> None:
        self._colours, self._known = np.zeros((HIGH, WIDE, 3)), np.zeros((HIGH, WIDE), bool)
        self._was_open = self._holds = False

    def add(
        self, colours: Array, seen: NDArray[np.bool_], near: NDArray[np.bool_], gripper: float
    ) -> None:
        """Put what is remembered into a picture, and remember what is seen in it. `near` is where
        something in the hand could be seen."""
        is_open = gripper > STILL_OPEN
        self._was_open = self._was_open or is_open
        holds = self._was_open and not is_open
        if holds and not self._holds:
            self._known[near] = False
        self._holds = holds
        lies = seen & ~near if holds else seen
        self._colours[lies], self._known[lies] = colours[lies], True
        hidden = self._known & ~seen
        colours[hidden], seen[hidden] = self._colours[hidden], True


def picture(
    view: View,
    area: Area,
    robot: Robot,
    joints: Array,
    hand: Sequence[float],
    memory: Memory | None = None,
) -> Picture:
    """What the network sees instead of this view. `hand` has the numbers in `skill.HAND`.

    Always call it from the same thread. Raises OSError with a sentence for the user."""
    view = _small(view)
    focal = view.lens.fx / WIDER
    lens = Lens(WIDE, HIGH, focal, focal, (WIDE - 1) / 2, (HIGH - 1) / 2)
    arm = _arm(robot).seen(joints, _clipped(hand[-1]), lens, view.position, view.rotation)
    places = _places(area, view.lens, view.position.tobytes(), view.rotation.tobytes())
    beyond = (places < 1e-6) | (places > (view.lens.width - 1 - 1e-6, view.lens.height - 1 - 1e-6))
    beyond = beyond.any(axis=1)
    wider = _places(area, lens, view.position.tobytes(), view.rotation.tobytes())
    behind = pictures.sample(arm, wider)[:, 0] > 0
    seen = ~(beyond | behind).reshape(HIGH, WIDE)
    near = slice(HIGH // 3, None)  # nearly all of it is table
    if beyond.mean() > 1 - ENOUGH or not seen[near].any():
        raise OSError(
            "The camera sees too little of the table in front of the arm. Aim it there, and "
            "calibrate it again."
        )
    colours = pictures.sample(view.image.astype(np.float32), places).reshape(HIGH, WIDE, 3)
    table = np.median(colours[near][seen[near]], axis=0)
    colours = _lit(colours, table)
    if memory:
        memory.add(colours, seen, _near(area, view.position, hand), hand[-1])
    return _draw(_filled(colours, seen, table), camera(area), hand)


@functools.cache
def camera(area: Area) -> tuple[Lens, Array, Array]:
    """The one whose pictures the network always gets, for this part of the table."""
    return scene.camera(area, WIDE, HIGH)


@functools.cache
def _table(area: Area) -> Array:
    """The place on the plane at `HEIGHT` that each pixel shows, x and y in metres."""
    lens, position, rotation = camera(area)
    rows, columns = np.mgrid[:HIGH, :WIDE]
    ways = np.stack(
        [(columns - lens.cx) / lens.fx, (rows - lens.cy) / lens.fy, np.ones((HIGH, WIDE))], -1
    )
    ways = ways @ rotation.T
    down = np.minimum(ways[..., 2], -1e-6)
    table: Array = position[:2] + ways[..., :2] * ((HEIGHT - position[2]) / down)[..., None]
    return table


def _near(area: Area, camera_at: Array, hand: Sequence[float]) -> NDArray[np.bool_]:
    """The pixels where something in the hand can be seen. The higher it is, the further behind its
    place it seems to lie."""
    middle = np.array(hand[:3], float)
    above = max(camera_at[2] - middle[2], 0.05)
    larger = (camera_at[2] - HEIGHT) / above
    there = camera_at[:2] + (middle[:2] - camera_at[:2]) * larger
    near: NDArray[np.bool_] = np.linalg.norm(_table(area) - there, axis=2) < NEAR * larger
    return near


@functools.lru_cache(maxsize=2)
def _places(area: Area, lens: Lens, position: bytes, rotation: bytes) -> Array:
    """Where a camera sees what each pixel of the standard one shows. It takes a while, and as long
    as the camera stands still, it stays the same."""
    there = np.frombuffer(position), np.frombuffer(rotation).reshape(3, 3)
    view = View(np.empty((0, 0, 3), np.uint8), 0, lens, *there)
    return viewpoint.places(view, *camera(area), HEIGHT)


def _small(view: View) -> View:
    """About as wide as the network's picture. Each pixel is the mean of those that it replaces."""
    lens, by = view.lens, max(1, round(view.lens.width / WIDE))
    high, wide = lens.height // by, lens.width // by
    blocks = view.image[: high * by, : wide * by].reshape(high, by, wide, by, 3)
    image = blocks.mean(axis=(1, 3)).round().astype(np.uint8)
    middle = ((lens.cx + 0.5) / by - 0.5, (lens.cy + 0.5) / by - 0.5)
    small = Lens(wide, high, lens.fx / by, lens.fy / by, *middle, lens.distortion)
    return replace(view, image=image, lens=small)


class _Arm:
    """Tells where a camera sees the arm, from its model alone."""

    def __init__(self, robot: Robot) -> None:
        alone = mujoco.MjSpec()
        robot.add_to(alone)
        alone.worldbody.add_camera(name="eye")
        self._robot, self._model = robot, alone.compile()
        self._data = mujoco.MjData(self._model)
        self._renderer = renderer_for(self._model, HIGH, WIDE)
        self._renderer.enable_segmentation_rendering()

    def seen(
        self, joints: Array, gripper: float, lens: Lens, position: Array, rotation: Array
    ) -> NDArray[np.float32]:
        """1 for the arm and a little around it, and 0 elsewhere: height x width x 1."""
        eye = self._model.camera("eye")
        eye.pos, eye.quat = position, frames.quaternion(rotation @ scene.TURN)
        eye.fovy = math.degrees(2 * math.atan(HIGH / 2 / lens.fy))
        self._data.qpos[:] = self._robot.qpos(joints, gripper)
        mujoco.mj_kinematics(self._model, self._data)
        mujoco.mj_camlight(self._model, self._data)
        self._renderer.update_scene(self._data, "eye")
        arm = np.pad(self._renderer.render()[..., 0] >= 0, MORE)
        for axis in (0, 1):
            arm = functools.reduce(
                np.logical_or, (np.roll(arm, step, axis) for step in range(-MORE, MORE + 1))
            )
        return arm[MORE:-MORE, MORE:-MORE, None].astype(np.float32)


@functools.lru_cache(maxsize=1)  # because each keeps a part of the graphics card for itself
def _arm(robot: Robot) -> _Arm:
    return _Arm(robot)


def _lit(colours: Array, table: Array) -> Array:
    """Without shadows on the table: they are its colour, only darker. Each arm throws others."""
    smooth = pictures.blur(colours.transpose(2, 0, 1).astype(np.float32)).transpose(1, 2, 0)
    length = np.linalg.norm(table)
    along = smooth @ table / length
    off = np.linalg.norm(smooth - along[..., None] * table / length, axis=2) / (along + 1)
    darker = np.maximum(1 - colours @ table / length**2, 0)
    shadow = np.clip((COLOURED - off) / (COLOURED - SHADOW), 0, 1) * darker
    lit: Array = colours + shadow[..., None] * table
    return lit


def _filled(colours: Array, seen: NDArray[np.bool_], table: Array) -> Array:
    """What isn't seen gets the colour beside it in its row, which runs across the table: of the
    two sides, the one that is more like the table."""
    if not seen.any():  # the arm hides everything
        return np.broadcast_to(table, colours.shape).copy()
    filled = colours.copy()
    for row, colour, clear in zip(filled, colours, seen, strict=True):
        ends = np.flatnonzero(np.diff(clear, prepend=True, append=True)).reshape(-1, 2)
        for start, end in ends if clear.any() else ():
            left, right = colour[:start][clear[:start]], colour[end:][clear[end:]]
            # At the edge of the picture there is only one, and no arm to look around.
            far = BESIDE if len(left) and len(right) else BESIDE // 3
            sides = [
                np.sort(side, axis=0)[len(side) // 2]  # `np.median` is much slower
                for side in (left[-far:], right[:far])
                if len(side)
            ]
            row[start:end] = min(sides, key=lambda side: float(np.linalg.norm(side - table)))
    known = np.flatnonzero(seen.any(axis=1))
    for row in np.flatnonzero(~seen.any(axis=1)):
        filled[row] = filled[known[abs(known - row).argmin()]]
    return filled


def _clipped(gripper: float) -> float:
    return min(max(gripper, 0.0), 1.0)


def _draw(image: Array, camera: tuple[Lens, Array, Array], hand: Sequence[float]) -> Picture:
    """The same hand for every arm. It looks the same after a quarter turn, as the numbers do."""
    lens, position, rotation = camera
    x, y, z, c, s, gripper = map(float, hand)
    middle, turn = np.array([x, y, z]), math.atan2(s, c) / 4
    ways = [
        np.array([math.cos(turn + quarter), math.sin(turn + quarter), 0])
        for quarter in np.arange(4) * math.pi / 2
    ]
    tips = [middle + _clipped(gripper) * OPEN / 2 * way for way in ways]
    up = np.array([0, 0, FINGER])
    lines = [(tip, tip + up) for tip in tips]
    lines += itertools.pairwise([*tips, tips[0]])
    lines += [(middle * [1, 1, 0], middle * [1, 1, 0] + CROSS / 2 * way) for way in ways]
    points = (np.array(lines) - position) @ rotation
    far = np.maximum(points[..., 2:], 0.01)  # a large arm can put its hand where that camera is
    ends = pictures.bend((points[..., :2] / far).reshape(-1, 2), lens)
    rows, columns = np.ogrid[:HIGH, :WIDE]
    ink = np.zeros((HIGH, WIDE))
    for (ax, ay), (bx, by) in ends.reshape(-1, 2, 2):
        along = np.array([bx - ax, by - ay])
        part = ((columns - ax) * along[0] + (rows - ay) * along[1]) / max(along @ along, 1e-9)
        part = np.clip(part, 0, 1)
        away = np.hypot(columns - ax - part * along[0], rows - ay - part * along[1])
        ink = np.maximum(ink, np.clip(THICK / 2 + 0.5 - away, 0, 1))
    drawn: Picture = (image * (1 - ink[..., None])).clip(0, 255).round().astype(np.uint8)
    return drawn
