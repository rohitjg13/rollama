"""Rotations. Quaternions are w, x, y, z, as everywhere in ropaca. See docs/conventions.md."""

import math

import numpy as np

from ropaca.types import Array

type Quaternion = tuple[float, float, float, float]


def matrix(rotation: Quaternion) -> Array:
    w, x, y, z = np.asarray(rotation, dtype=float) / np.linalg.norm(rotation)
    return np.array(
        [
            [1 - 2 * (y * y + z * z), 2 * (x * y - w * z), 2 * (x * z + w * y)],
            [2 * (x * y + w * z), 1 - 2 * (x * x + z * z), 2 * (y * z - w * x)],
            [2 * (x * z - w * y), 2 * (y * z + w * x), 1 - 2 * (x * x + y * y)],
        ]
    )


def quaternion(rotation: Array) -> Quaternion:
    """The one with w >= 0, of the two that mean the same rotation."""
    r = np.asarray(rotation, dtype=float)
    # Four times each squared part. Working from the largest keeps clear of dividing by zero.
    squares = [
        1 + r[0, 0] + r[1, 1] + r[2, 2],
        1 + r[0, 0] - r[1, 1] - r[2, 2],
        1 - r[0, 0] + r[1, 1] - r[2, 2],
        1 - r[0, 0] - r[1, 1] + r[2, 2],
    ]
    rows = [
        [squares[0], r[2, 1] - r[1, 2], r[0, 2] - r[2, 0], r[1, 0] - r[0, 1]],
        [r[2, 1] - r[1, 2], squares[1], r[0, 1] + r[1, 0], r[0, 2] + r[2, 0]],
        [r[0, 2] - r[2, 0], r[0, 1] + r[1, 0], squares[2], r[1, 2] + r[2, 1]],
        [r[1, 0] - r[0, 1], r[0, 2] + r[2, 0], r[1, 2] + r[2, 1], squares[3]],
    ]
    q = np.array(rows[int(np.argmax(squares))])
    q /= np.linalg.norm(q) * (-1 if q[0] < 0 else 1)
    return float(q[0]), float(q[1]), float(q[2]), float(q[3])


def from_rpy(roll: float, pitch: float, yaw: float) -> Quaternion:
    """Turn about the fixed x axis, then y, then z, as in URDF."""
    cr, sr = math.cos(roll / 2), math.sin(roll / 2)
    cp, sp = math.cos(pitch / 2), math.sin(pitch / 2)
    cy, sy = math.cos(yaw / 2), math.sin(yaw / 2)
    return (
        cr * cp * cy + sr * sp * sy,
        sr * cp * cy - cr * sp * sy,
        cr * sp * cy + sr * cp * sy,
        cr * cp * sy - sr * sp * cy,
    )


def rpy(rotation: Array) -> tuple[float, float, float]:
    """The reverse of `from_rpy`, for a matrix."""
    flat = math.hypot(rotation[0, 0], rotation[1, 0])
    pitch = math.atan2(-rotation[2, 0], flat)
    if flat < 1e-9:  # straight up or down, where roll and yaw turn about the same axis
        return 0.0, pitch, math.atan2(-rotation[0, 1], rotation[1, 1])
    roll = math.atan2(rotation[2, 1], rotation[2, 2])
    return roll, pitch, math.atan2(rotation[1, 0], rotation[0, 0])


def pointing_down(turn: float) -> Quaternion:
    """A tool aimed straight at the table, whose fingers close along the direction `turn`.

    The turn is measured anticlockwise from +x, seen from above.
    """
    c, s = math.cos(turn), math.sin(turn)
    return quaternion(np.array([[-s, c, 0], [c, s, 0], [0, 0, -1]]))
