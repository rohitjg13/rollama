"""Where the sheet lies in front of the arm, from the points of it that the arm has touched.

The same touches also show how far off the zero points of the joints are. But they can't tell
everything. If the first joint's zero is wrong, that looks exactly as if the sheet were turned, and
a joint that turns the hand about its own axis doesn't move the fingertips. So every zero point is
taken for nearly right, and changes only as far as the touches prove it. For the first joint, that
does no harm: the camera's place comes from the same touches, so it is turned by the same angle.
"""

import math
from collections.abc import Mapping
from dataclasses import dataclass

import numpy as np

from ropaca.calibration import NotGoodEnough
from ropaca.calibration.sheet import POINTS
from ropaca.kinematics import Kinematics
from ropaca.types import Array

type Touches = Mapping[str, Array]  # for each letter, the angles that the joints read
type Points = Mapping[str, tuple[float, float]]  # in the frame of the sheet

FEWEST = 4
# What to expect, as standard deviations: how far a touch is off in each direction, how high the
# tool is above the table while the fingertips touch it, and how far off a joint's zero point is.
HAND, HEIGHT, ZERO = 0.0015, 0.002, math.radians(2)
# The zero points only change if that makes the squared errors, as parts of the above, smaller by
# this. If all of them are right, careless touches gain more than this about once in 20 times.
PROOF = 3.0
# Metres. A careful touch is off by 1 or 2 mm, and the points are at least 50 mm apart.
WRONG = 0.008
# A zero point that is further off than this isn't a small mistake. Then the touches alone can't
# say exactly how far, because all of the above expects nearly right ones.
FAR = math.radians(10)


@dataclass(frozen=True)
class Touched:
    """The sheet in the base frame, and what the touches say about the arm."""

    position: tuple[float, float]  # of the sheet's middle, on the table
    turn: float  # anticlockwise, seen from above
    shift: Array  # what to add to the angle that each joint reads, in radians
    errors_mm: dict[str, float]  # how far each touch still is from its point


class Mistaken(NotGoodEnough):
    """The touches contradict each other. If one touch or one joint explains it, `letter` or
    `joint` says which."""

    def __init__(self, why: str, letter: str | None = None, joint: int | None = None) -> None:
        super().__init__(why)
        self.letter, self.joint = letter, joint


@dataclass(frozen=True)
class _Fit:
    guess: Array  # x, y, turn, the tool's height at the table, and the shift of every joint
    off: Array  # for each touch, how far it is from its point, in x, y and z
    cost: float  # all squared errors, as parts of what is to be expected

    @property
    def worst(self) -> float:
        return float(np.linalg.norm(self.off, axis=1).max())


def fit(
    kinematics: Kinematics,
    touches: Touches,
    points: Points = POINTS,
    *,
    zeros_are_right: bool = False,
) -> Touched:
    """Raises NotGoodEnough. The more points there are, and the further apart, the better.

    Without a printed sheet, `points` can be any others that lie flat on the table. If nobody can
    correct the zero points of this arm, `zeros_are_right`: then the shift is 0.
    """
    if len(touches) < FEWEST:
        raise NotGoodEnough(f"It takes at least {FEWEST} points. Touch some more.")
    found = _solve(kinematics, touches, points)
    unchanged = _solve(kinematics, touches, points, zero=1e-9)
    if zeros_are_right or unchanged.cost - found.cost < PROOF:
        found = unchanged
    if found.worst > WRONG:
        raise _explain(kinematics, touches, points, found)
    x, y, turn, _, *shift = found.guess.tolist()
    if zeros_are_right:
        shift = [0.0 for _ in shift]
    joint = int(np.argmax(np.abs(shift)))
    if abs(shift[joint]) > FAR:
        name = kinematics.robot.profile.joints[joint].name
        raise Mistaken(
            f"The zero point of `{name}` is about {math.degrees(abs(shift[joint])):.0f} degrees "
            "off. Set the zero points again, and then touch the points again.",
            joint=joint,
        )
    errors = 1000 * np.linalg.norm(found.off, axis=1)
    return Touched((x, y), turn, np.array(shift), dict(zip(touches, errors.tolist(), strict=True)))


def _solve(kinematics: Kinematics, touches: Touches, points: Points, zero: float = ZERO) -> _Fit:
    """The most likely explanation of the touches: least squares, by Gauss-Newton."""
    read = np.array(list(touches.values()))
    marks = np.array([points[letter] for letter in touches])
    joints = read.shape[1]

    def tips(shift: Array) -> Array:
        return np.array([kinematics.tool(angles + shift).position for angles in read])

    def miss(guess: Array) -> Array:
        """Every error, as a part of what is to be expected."""
        x, y, turn, height = guess[:4]
        there = np.column_stack([marks @ _turned(turn) + (x, y), np.full(len(marks), height)])
        off = tips(guess[4:]) - there
        return np.concatenate([off.ravel() / HAND, [height / HEIGHT], guess[4:] / zero])

    # The best place for the sheet if all zero points are right.
    guess = np.array([*lay(marks, tips(np.zeros(joints))[:, :2]), 0, *np.zeros(joints)])
    nudges = 1e-6 * np.eye(len(guess))
    for _ in range(20):
        now = miss(guess)
        slopes = np.array([miss(guess + nudge) - now for nudge in nudges]).T / 1e-6
        step = np.linalg.lstsq(slopes, -now)[0]
        guess = guess + step
        if abs(step).max() < 1e-7:
            break
    now = miss(guess)
    return _Fit(guess, now[: 3 * len(marks)].reshape(-1, 3) * HAND, float(now @ now))


def lay(marks: Array, there: Array) -> tuple[float, float, float]:
    """How to lay the sheet so that its points get as close to these places as they can: x and y of
    its middle, and its turn."""
    a, b = (marks - marks.mean(axis=0)).T, (there - there.mean(axis=0)).T
    turn = math.atan2(a[0] @ b[1] - a[1] @ b[0], a[0] @ b[0] + a[1] @ b[1])
    x, y = there.mean(axis=0) - marks.mean(axis=0) @ _turned(turn)
    return float(x), float(y), turn


def _turned(angle: float) -> Array:
    """Multiplied with rows of points from the left, this turns them anticlockwise."""
    c, s = math.cos(angle), math.sin(angle)
    return np.array([[c, s], [-s, c]])


def _explain(kinematics: Kinematics, touches: Touches, points: Points, found: _Fit) -> Mistaken:
    """Looks for a single mistake that explains it all."""
    reasons = []
    for letter in touches:
        others = {other: touches[other] for other in touches if other != letter}
        rest = _solve(kinematics, others, points)
        x, y, turn, _, *shift = rest.guess
        tip = np.array(kinematics.tool(touches[letter] + shift).position[:2])
        spot = (tip - (x, y)) @ _turned(-turn)
        away = {other: math.dist(spot, point) for other, point in points.items()}
        nearest = min(away, key=away.__getitem__)
        if nearest != letter and away[nearest] < 2 * WRONG:
            why = f"At {letter}, the fingertips were on {nearest}. Touch {letter} again."
        else:
            why = (
                f"The touch at {letter} is {1000 * away[letter]:.0f} mm off, and the others fit "
                f"together. Touch {letter} again."
            )
        reasons.append((rest.worst, Mistaken(why, letter=letter)))
    for joint, name in enumerate(kinematics.robot.profile.joints):
        signs = np.where(np.arange(len(kinematics.robot.home)) == joint, -1, 1)
        other_way = {letter: signs * read for letter, read in touches.items()}
        turned = _solve(kinematics, other_way, points)
        why = f"`{name.name}` seems to count backwards. Then all the touches would fit together."
        reasons.append((turned.worst, Mistaken(why, joint=joint)))
    worst, reason = min(reasons, key=lambda each: each[0])
    if worst < WRONG:
        return reason
    return Mistaken(
        f"The touches don't fit together: one is {1000 * found.worst:.0f} mm off. Did the sheet "
        "move, or were two points mixed up? Touch all of them again. If that doesn't help, the "
        "zero points of the joints are too far off."
    )
