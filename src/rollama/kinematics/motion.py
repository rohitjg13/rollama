"""Movements through a list of postures, timed so that they keep every limit of the arm."""

import math
from collections.abc import Sequence

import numpy as np

from rollama.kinematics.solver import Kinematics
from rollama.types import Array

# Each stretch from one posture to the next is checked at this many places. In between, the arm may
# be a little faster still, and the margin covers that.
PLACES = 40
MARGIN = 1.01


class Motion:
    """A movement that starts and ends at rest."""

    def __init__(self, duration: float, postures: Array, knots: Array, curves: Array) -> None:
        self.duration = duration  # seconds
        self._postures = postures
        self._knots = knots
        self._curves = curves

    def at(self, time: float) -> Array:
        """The joint angles after this many seconds. After the end, the arm stays where it is."""
        time = max(time, 0)
        if time >= self.duration:
            last: Array = self._postures[-1].copy()
            return last
        along = self._knots[-1] * _ease(time / self.duration)
        i = min(int(np.searchsorted(self._knots, along, side="right")), len(self._curves)) - 1
        a, b, c, d = self._curves[i]
        x = along - self._knots[i]
        joints: Array = a + x * (b + x * (c + x * d))
        # The curve stays between the two postures, but rounding could push it over a joint limit.
        return joints.clip(*np.sort(self._postures[i : i + 2], axis=0))


def plan(kinematics: Kinematics, path: Sequence[Array], speed: float) -> Motion:
    """A smooth movement through every posture of `path`, at `speed` (0 to 1) of the arm's limits.

    One clock runs the whole movement, so a sharp corner in the path slows down all of it.
    """
    if not 0 < speed <= 1:
        raise ValueError(f"The speed has to be above 0 and at most 1. This is {speed}.")
    robot = kinematics.robot
    top_speed = robot.profile.limits.max_tool_speed_mps
    postures = np.array(path)
    postures = postures[np.append(True, np.any(np.diff(postures, axis=0), axis=1))]
    if len(postures) == 1:
        return Motion(0, postures, np.zeros(1), np.zeros((0, 4, len(robot.home))))

    # A stretch gets as much of the time as it would take on its own, from rest to rest. If it were
    # shared out by distance, one tiny stretch with sharp corners would slow down everything.
    steps = np.abs(np.diff(postures, axis=0))
    tools = np.array([kinematics.tool(joints).position for joints in postures])
    lengths = np.maximum(
        np.maximum(1.5 * steps / robot.max_speed, np.sqrt(6 * steps / robot.max_accel)).max(axis=1),
        1.5 * np.linalg.norm(np.diff(tools, axis=0), axis=1) / top_speed,
    )
    knots = np.append(0, np.cumsum(lengths))
    curves = _curves(postures, lengths)

    # Try it out, as if the whole movement took one second.
    x = np.linspace(0, lengths, PLACES, axis=1)
    clock = np.linspace(0, 1, 10_001)
    time = np.interp(knots[:-1, None] + x, knots[-1] * _ease(clock), clock)[..., None]
    pace = knots[-1] * 30 * (time * (1 - time)) ** 2
    change = knots[-1] * 60 * time * (1 - time) * (1 - 2 * time)
    a, b, c, d = curves[:, :, None].swapaxes(0, 1)
    x = x[..., None]
    slope, bend = b + x * (2 * c + x * 3 * d), 2 * c + x * 6 * d
    joints = a + x * (b + x * (c + x * d))
    tools = np.array([[kinematics.tool(q).position for q in stretch] for stretch in joints])

    turning = np.abs(slope * pace) / robot.max_speed
    pushing = np.abs(bend * pace**2 + slope * change) / robot.max_accel
    moving = np.linalg.norm(np.diff(tools, axis=1) / np.diff(time, axis=1), axis=2) / top_speed
    # Twice the time is half the speed and a quarter of the acceleration.
    duration = max(turning.max() / speed, moving.max() / speed, math.sqrt(pushing.max() / speed))
    return Motion(MARGIN * float(duration), postures, knots, curves)


def _ease[T: (float, Array)](part: T) -> T:
    """From 0 to 1, starting and ending at rest, and without a jerk."""
    return part**3 * (10 - 15 * part + 6 * part**2)


def _curves(postures: Array, lengths: Array) -> Array:
    """A cubic for every stretch and joint, as four coefficients.

    An ordinary cubic spline swings past the postures, and then past the joint limits. Here a joint
    that turns back at a posture stops there first, so it always stays between the postures before
    and after (Fritsch and Butland, 1984).
    """
    long = lengths[:, None]
    slopes = np.diff(postures, axis=0) / long
    before, after = slopes[:-1], slopes[1:]
    near, far = long[:-1] + 2 * long[1:], 2 * long[:-1] + long[1:]
    onward = before * after > 0
    middle = np.zeros_like(before)
    np.divide((near + far) * before * after, near * after + far * before, middle, where=onward)
    tangents = np.vstack([slopes[:1], middle, slopes[-1:]])
    start, end = tangents[:-1], tangents[1:]
    return np.stack(
        [
            postures[:-1],
            start,
            (3 * slopes - 2 * start - end) / long,
            (start + end - 2 * slopes) / long**2,
        ],
        axis=1,
    )
