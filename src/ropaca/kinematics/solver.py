"""Where the tool is for given joint angles, and which joint angles put it somewhere.

MuJoCo knows the geometry, so this works for any arm that a profile can describe. An arm with few
joints can't take every angle at every place, so the place always comes first.
"""

import copy
import math
from collections.abc import Callable, Iterator
from typing import NamedTuple

import mujoco
import numpy as np

from ropaca import frames
from ropaca.protocol import Pose
from ropaca.robot import TOOL, Robot
from ropaca.types import Array

# How far the tool may be from the place asked for, in metres.
CLOSE = 0.001
# Radians. No arm is more exact than this, so a tolerance of 0 means this.
EXACT = 0.001

# The solver goes through these stages. In each, one radian counts as this many metres of error.
# First the angle counts for nothing, because it doesn't matter if the arm can't get to the place.
# At the end it counts for nothing again, so that it never keeps the tool from its place.
ANGLE_WEIGHTS = (0.0, 0.05, 0.005, 0.0)
STEPS = 10  # in each stage. After that, another start does more good than more steps
# A place further away than this pulls no harder, or it would throw the arm into its joint limits.
PULL = 0.1

# One start isn't enough, because the arm can get stuck at a joint limit. The others come from these
# random postures. Some are drawn from beyond the limits and then moved onto them, because answers
# in those corners are the hardest to find.
POSTURES = 3000
BEYOND = 0.2
STARTS = 24
APART = 1.0  # radians, in some joint, between any two starts. Closer ones end in the same place
ENOUGH = 8  # starts that end equally well. By then, a better answer is very unlikely

# How far one posture on a straight line may be from the next: in metres, in angle and in any joint.
STRIDE, SWING, JUMP = 0.01, 0.1, 0.2

# What can be said of an answer, best first.
FITS, HITS, MISSES = range(3)


class OutOfReach(Exception):
    """The arm can't get there. The numbers say how close it came."""

    def __init__(self, why: str, distance: float, tilt: float, turn: float) -> None:
        super().__init__(why)
        self.distance = distance  # metres still missing
        self.tilt = tilt  # radians off the direction asked for
        self.turn = turn  # radians of turn about that direction


class _Goal(NamedTuple):
    position: Array
    rotation: Array | None  # None if any angle will do
    counts: Array  # how much each part of the error counts, from 0 to 1


class _Miss(NamedTuple):
    distance: float
    tilt: float
    turn: float


class _Answer(NamedTuple):
    rank: tuple[int, int, int]  # lower is better
    joints: Array
    miss: _Miss


class Kinematics:
    """Not for two threads at once: it has one working copy of the arm, and keeps moving it."""

    def __init__(self, robot: Robot, ahead: float = 0, aside: float = 0) -> None:
        """If the hand holds a pen, its tip can be the tool. That is this far `ahead` of the hand's
        own tool point. Or the tool is this far `aside`, along the line on which the fingers close.
        """
        self.robot = robot
        self._model = copy.copy(robot.model)
        self._data = mujoco.MjData(self._model)
        self._site = self._model.site(TOOL).id
        _, across, forward = frames.matrix(tuple(self._model.site_quat[self._site])).T
        self._model.site_pos[self._site] += ahead * forward + aside * across
        self._low, self._high = robot.limits.T
        # How far each joint of the model moves with each joint of the arm. The model also has
        # fingers, and some arms have joints that follow another one.
        nudges = np.eye(len(robot.home)) * 0.001
        moved = [robot.qpos(robot.home + n, 0) - robot.qpos(robot.home - n, 0) for n in nudges]
        self._follow = np.transpose(moved) / 0.002

        beyond = BEYOND * (self._high - self._low)
        drawn = np.random.default_rng(0).uniform(
            self._low - beyond, self._high + beyond, (POSTURES, len(robot.home))
        )
        self._postures = drawn.clip(self._low, self._high)
        self._places = np.array([self._place(joints) for joints in self._postures])

    def tool(self, joints: Array) -> Pose:
        """Where the tool is with the arm like this."""
        self._move(joints)
        x, y, z = self._data.site_xpos[self._site].tolist()
        rotation = self._data.site_xmat[self._site].reshape(3, 3)
        return Pose(position=(x, y, z), rotation=frames.quaternion(rotation))

    def reach(
        self,
        pose: Pose,
        start: Array,
        *,
        tilt: float = math.radians(5),
        turn: float = math.radians(5),
        clear: Callable[[Array], bool] | None = None,
    ) -> Array:
        """Joint angles that put the tool at `pose`. Raises OutOfReach if there are none.

        The place is right to within a millimetre. The tool may point up to `tilt` away from the
        direction asked for, and be turned by up to `turn` about it. Of the answers it finds, it
        gives the one with the best angle, and then the one nearest to `start`. `clear` says whether
        a posture is free of collisions, and an answer that isn't doesn't count.
        """
        goal = _goal(pose, tilt, turn)
        answers: list[_Answer] = []
        for first in self._starts(goal, start):
            joints = self._solve(goal, first)
            miss = self._miss(goal, joints)
            fits = miss.distance <= CLOSE and not _angle_problem(miss, tilt, turn)
            verdict = MISSES if not fits else FITS if clear is None or clear(joints) else HITS
            # Whole millimetres and degrees, since nothing finer matters.
            away = 0 if miss.distance <= CLOSE else math.ceil(miss.distance * 1000)
            off = math.hypot(miss.tilt * goal.counts[3], miss.turn * goal.counts[5])
            angle = 0 if away else round(math.degrees(off))
            answers.append(_Answer((verdict, away, angle), joints, miss))
            ranks = [answer.rank for answer in answers]
            best = min(ranks)
            if best == (FITS, 0, 0) or (best[0] != HITS and ranks.count(best) == ENOUGH):
                break
        rank, joints, miss = min(
            answers, key=lambda a: (a.rank, float(np.linalg.norm(a.joints - start)))
        )
        if rank[0] == FITS:
            return joints
        if rank[0] == HITS:
            why = "The arm can get there, but it would hit something."
        elif miss.distance <= CLOSE:
            why = f"The arm can get there, but {_angle_problem(miss, tilt, turn)}"
        else:
            why = self._distance_problem(goal, joints)
        raise OutOfReach(why, *miss)

    def near(self, pose: Pose, start: Array, *, tilt: float, turn: float) -> Array:
        """The posture that gets the tool closest to `pose`, on the way from `start`.

        Unlike `reach`, it always has an answer, takes the first one that it finds, and says nothing
        about how good it is. The place comes first. The two tolerances only say which angle counts
        for more."""
        return self._solve(_goal(pose, tilt, turn), start)

    def line(
        self,
        start: Array,
        pose: Pose,
        *,
        tilt: float,
        turn: float,
        clear: Callable[[Array], bool] | None = None,
        steady: bool = False,
    ) -> list[Array]:
        """Postures that take the tool in a straight line from where it is at `start` to `pose`.

        The first one is `start`. They are so close together that the tool also stays within a
        millimetre of the line between them, if every joint moves evenly from one to the next.
        `tilt` and `turn` only count at the end. On the way the tool turns smoothly from one angle
        to the other, as closely as the arm can follow. If the pose has no rotation, the tool keeps
        the one it has as well as it can.

        If the wrist would get to its limit on the way, the hand makes a full turn, unless it has to
        be `steady`.
        """
        goal = _goal(pose, tilt, turn)
        path = self._follow_line(start, goal, 0)
        still = float(self._error(goal, path[-1])[5])
        if abs(still) > max(turn, EXACT) and not steady:
            # The wrist has stopped at its limit. A full turn the other way ends at the same angle.
            path = self._follow_line(start, goal, -math.copysign(math.tau, still))

        miss = self._miss(goal, path[-1])
        if problem := _angle_problem(miss, tilt, turn):
            raise OutOfReach(f"The arm can get to the end of the line, but {problem}", *miss)
        for joints in path[1:]:
            if clear is not None and not clear(joints):
                why = "The arm would hit something on the way along the straight line."
                raise OutOfReach(why, *self._miss(goal, joints))
        return path

    def _follow_line(self, start: Array, goal: _Goal, spin: float) -> list[Array]:
        """`spin` is how much the hand turns about its own axis, besides what it has to."""
        self._move(start)
        begin = self._data.site_xpos[self._site].copy()
        way = goal.position - begin
        before, after, swing = np.zeros(4), np.zeros(4), np.zeros(3)
        mujoco.mju_mat2Quat(before, self._data.site_xmat[self._site])
        if goal.rotation is not None:
            mujoco.mju_mat2Quat(after, goal.rotation.ravel())
            mujoco.mju_subQuat(swing, after, before)

        def between(part: float) -> _Goal:
            turned, rotation = before.copy(), np.zeros(9)
            mujoco.mju_quatIntegrate(turned, swing, part)
            mujoco.mju_quatIntegrate(turned, np.array([0, 0, spin]), part)
            mujoco.mju_quat2Mat(rotation, turned)
            return _Goal(begin + part * way, rotation.reshape(3, 3), goal.counts)

        angle = float(np.linalg.norm(swing)) + abs(spin)
        count = math.ceil(max(np.linalg.norm(way) / STRIDE, angle / SWING, 1))
        ahead = [i / count for i in range(count, 0, -1)]  # what is left, the nearest part last
        path, done = [start], 0.0
        while ahead:
            part, last = ahead[-1], path[-1]
            joints = self._solve(between(part), last)
            off = max(
                self._miss(between(part), joints).distance,
                self._miss(between((done + part) / 2), (last + joints) / 2).distance,
            )
            if off <= CLOSE / 2 and np.abs(joints - last).max() <= JUMP:
                path.append(joints)
                done = ahead.pop()
            elif part - done > 1 / count / 64:
                ahead.append((done + part) / 2)  # try half of that first
            else:
                miss = self._miss(goal, last)
                left = f"{miss.distance * 1000:.0f} mm before its end"
                raise OutOfReach(f"The arm can't follow the straight line. It stops {left}.", *miss)
        return path

    def furthest(self) -> float:
        """How far from the first axis the tool can get, sideways and not below the table."""
        # The best it can do towards a place that is very far in front of it.
        ahead = _Goal(np.array([100.0, 0, 0]), None, np.ones(6))
        tries = [self._solve(ahead, start) for start in self._starts(ahead, self.robot.home)]
        places = [self._place(joints) for joints in tries]
        # If the table is in the way of those, the best of the random postures has to do.
        return max(math.hypot(x, y) for x, y, z, *_ in [*places, *self._places] if z >= 0)

    # --- Finding joint angles -----------------------------------------------------------------

    def _starts(self, goal: _Goal, start: Array) -> Iterator[Array]:
        """The given posture, home, and then ones that are almost right but unlike each other."""
        yield start
        place = goal.position if goal.rotation is None else _row(goal.position, goal.rotation)
        order = np.argsort(np.linalg.norm(self._places[:, : len(place)] - place, axis=1))
        others = np.vstack([self.robot.home, self._postures[order[:200]]])
        for _ in range(STARTS):
            others = others[np.abs(others - start).max(axis=1) > APART]
            if not len(others):
                return
            start = others[0]
            yield start

    def _solve(self, goal: _Goal, joints: Array) -> Array:
        """The posture near `joints` that puts the tool at the goal, or the closest it gets to that.

        Every step is a small least-squares problem, with the joint limits as bounds. One that
        doesn't bring the tool closer is taken back, and the next one is more careful.
        """
        size = len(joints)
        step, work = np.zeros(size), np.zeros((size, size + 7))
        joints = joints.clip(self._low, self._high)
        for weight in ANGLE_WEIGHTS if goal.rotation is not None else (0.0,):
            weights = goal.counts * [1, 1, 1, weight, weight, weight]
            error = self._error(goal, joints) * weights
            care, closer = 1e-3, True
            for _ in range(STEPS):
                if closer:
                    slopes = self._slopes(goal) * weights[:, None]
                    wanted = error.copy()
                    wanted[:3] *= PULL / max(PULL, float(np.linalg.norm(error[:3])))
                    bend, toward = slopes.T @ slopes, slopes.T @ wanted
                step[:] = 0
                mujoco.mju_boxQP(
                    step,
                    work,
                    None,
                    bend + care * np.eye(size),
                    -toward,
                    self._low - joints,
                    self._high - joints,
                )
                tried = self._error(goal, joints + step) * weights
                closer = bool(tried @ tried < error @ error)
                if closer:
                    joints, error, care = joints + step, tried, max(care / 5, 1e-9)
                else:
                    care *= 5
                if np.abs(step).max() < 1e-6:
                    break
            if weight == 0 and np.linalg.norm(error[:3]) > CLOSE:
                break
        return joints.clip(self._low, self._high)

    def _move(self, joints: Array) -> None:
        self._data.qpos[:] = self.robot.qpos(joints, 0)
        mujoco.mj_kinematics(self._model, self._data)

    def _place(self, joints: Array) -> Array:
        self._move(joints)
        return _row(self._data.site_xpos[self._site], self._data.site_xmat[self._site])

    def _miss(self, goal: _Goal, joints: Array) -> _Miss:
        x, y, z, a, b, turn = self._error(goal, joints).tolist()
        return _Miss(math.hypot(x, y, z), math.hypot(a, b), abs(turn))

    def _error(self, goal: _Goal, joints: Array) -> Array:
        """What is missing: three metres in the base frame, then three radians in the goal's."""
        self._move(joints)
        gap = goal.position - self._data.site_xpos[self._site]
        if goal.rotation is None:
            return np.array([*gap, 0, 0, 0])
        (_, ay, az), (_, by, bz), (_, _, cz) = (
            goal.rotation.T @ self._data.site_xmat[self._site].reshape(3, 3)
        ).tolist()
        tilt, about = math.atan2(math.hypot(az, bz), cz), math.atan2(-az, bz)
        turn = math.atan2(ay, by)
        return np.array([*gap, tilt * math.cos(about), tilt * math.sin(about), turn])

    def _slopes(self, goal: _Goal) -> Array:
        """How much of the error each joint takes away, per radian, from where the arm is now."""
        model, data = self._model, self._data
        slopes = np.zeros((6, model.nv))
        mujoco.mj_comPos(model, data)  # mj_jacSite reads its results
        mujoco.mj_jacSite(model, data, slopes[:3], slopes[3:], self._site)
        if goal.rotation is not None:
            slopes[3:] = goal.rotation.T @ slopes[3:]
        moved: Array = slopes @ self._follow
        return moved

    def _distance_problem(self, goal: _Goal, joints: Array) -> str:
        x, y, up = self._error(goal, joints)[:3].tolist()
        missing, radius = math.hypot(x, y, up), math.hypot(*goal.position[:2])
        away = (x * goal.position[0] + y * goal.position[1]) / max(radius, 1e-9)
        most, how = max(
            (away, "too far away"),
            (-away, "too close to the arm"),
            (up, "too high"),
            (-up, "too low"),
        )
        # What is missing can also lie to the side, if the first joint can't turn far enough.
        where = how if most > 0.7 * missing else "out of reach"
        return f"That place is {missing * 1000:.0f} mm {where}."


def _goal(pose: Pose, tilt: float, turn: float) -> _Goal:
    rotation = None if pose.rotation is None else frames.matrix(pose.rotation)
    # If one angle may be off by more than the other, it counts for less.
    lean, about = max(tilt, EXACT), max(turn, EXACT)
    least = min(lean, about)
    counts = np.array([1, 1, 1, least / lean, least / lean, least / about])
    return _Goal(np.array(pose.position), rotation, counts)


def _row(position: Array, rotation: Array) -> Array:
    """A place and an angle as twelve numbers, in which one radian is as far as 10 cm."""
    return np.concatenate([position, 0.07 * rotation.ravel()])


def _angle_problem(miss: _Miss, tilt: float, turn: float) -> str:
    """What is wrong with the angle, or nothing if it is within the tolerances."""
    for off, allowed, how in (miss.tilt, tilt, "lean"), (miss.turn, turn, "be turned"):
        if not off <= max(allowed, EXACT):  # and not `>`, which would let NaN through
            return (
                f"the gripper would {how} {math.degrees(off):.3g} degrees away from the angle "
                f"asked for. At most {math.degrees(allowed):.3g} are allowed."
            )
    return ""
