"""Works out how the arm can get somewhere and hold something. It never moves the arm."""

import functools
import itertools
import math
from collections.abc import Callable, Iterable, Iterator, Sequence
from typing import NamedTuple

import numpy as np

from ropaca import frames
from ropaca.kinematics import Kinematics, OutOfReach
from ropaca.protocol import HOVER, Grasp, Pose, Refused, Target
from ropaca.robot import Robot
from ropaca.types import Array

# How far the hand may lean, and how far it may be turned, where the skill doesn't say.
TILT = math.radians(15)
TURN = math.radians(10)

# Above a thing the hand may lean as much as it has to. Asking for a straight hand there as well
# would make many places look out of reach that aren't.
RELAXED = math.radians(45)
ANY_TURN = math.pi

# The hand works this much higher than it has to, because no real arm is exact. Fingers go at most
# this far down over a thing.
SPARE = 0.003
GRIP_DEPTH = 0.025

# Radians for each metre: how far a joint may turn while the hand comes straight up. An arm with
# five or six joints needs up to 7. One with more can also swing its elbow, which takes long.
GENTLE = 10

# Radians. How far any joint turns between two looks at whether something is in the way.
LOOK = 0.03

# Metres. How much lower than at both ends the hand may come on its way. It starts and ends high
# enough to pass over what stands on the table, but not by much.
DIP = 0.02

# How many postures to try for a detour, and how far they may be from both ends, in radians.
DETOURS, ASIDE = 200, 0.5

# Millimetres. From here the hand goes down until it touches something, to see how low it can get.
DESCENT = 50

# How many openings to look at while the gripper closes. A finger that swings is lowest halfway.
CLOSING = 30

# Between a thing and a finger that can't move out of its way. Wide enough for a small mistake in
# where the thing is, and narrow enough that the other finger doesn't have to push it far.
GAP = 0.012

# Where the angle of the hand doesn't matter, these are tried.
ALL_AROUND = tuple(math.radians(turn) for turn in (0, 90, 180, 270, 45, 135, 225, 315))

# What the hand puts down falls the last bit, or it would press on the table with any small mistake.
DROP = 0.002
# How much further the fingers open to let go of something, where there is no room to open them all
# the way.
LETTING_GO = 0.012

# Two fingers push better than one, because the thing can't turn away. So the gripper is open by
# this part of its width. Then a cube is equally far from the hand, whether one of its sides lies
# against the fingers or one of its corners sits between them.
PUSHING = 0.4
# How far behind the thing the hand comes down.
BEHIND = 0.010

# A pen stops at a corner that turns more than this. It draws through all the others.
SHARP = math.radians(30)

# What the skill has seen is in the way of a finger that comes closer to it than this.
NEIGHBOUR = 0.025

type Obstacle = Callable[[Array, float], str | None]


class Held(NamedTuple):
    """What the hand holds: where it lay, and where the tool was when the fingers closed on it."""

    target: Target
    tool: Pose
    opening: float  # how far open the gripper is with this in it


class Planner:
    def __init__(
        self, robot: Robot, kinematics: Kinematics, obstacle: Obstacle, tilt: float = TILT
    ):
        """`tilt` is how far the hand may lean when it holds something."""
        self.robot = robot
        self.kinematics = kinematics
        self.obstacle = obstacle
        self.tilt = tilt

    @functools.cached_property
    def lowest(self) -> float:
        """How low the tool can point straight down without the hand ever touching the table.

        That depends on the hand alone. Close to the arm its own base can also be in the way, so
        this is the best of many distances.
        """

        def pose(distance: float, height: float) -> Pose:
            return Pose(position=(distance, 0, height), rotation=frames.pointing_down(0))

        lowest = DESCENT
        for distance in np.arange(0.05, self.kinematics.furthest(), 0.05).tolist():
            try:
                posture = self.reach(pose(distance, lowest / 1000), self.robot.home, gripper=1)
                while lowest > 0:
                    lower = pose(distance, (lowest - 1) / 1000)
                    posture = self.kinematics.reach(lower, posture, tilt=self.tilt, turn=TURN)
                    if self.free_to_move(posture, 1, 0):
                        break
                    lowest -= 1
            except (Refused, OutOfReach):
                continue
        # If it can't come down anywhere, that has another reason, which a movement will tell.
        return (lowest / 1000 if lowest < DESCENT else 0) + SPARE

    def reach(self, pose: Pose, start: Array, gripper: float) -> Array:
        """Joint angles for a pose. Raises Refused if there are none that are safe."""
        return self._reach(pose, start, self._clear(gripper))

    def _reach(self, pose: Pose, start: Array, clear: Callable[[Array], bool]) -> Array:
        try:
            return self.kinematics.reach(pose, start, tilt=self.tilt, turn=TURN, clear=clear)
        except OutOfReach as error:
            raise Refused("out_of_reach", str(error)) from None

    def free_to_move(self, joints: Array, gripper: float, opening: float) -> str | None:
        """What the hand would hit while the gripper moves to another opening. None if nothing."""
        openings = np.linspace(gripper, opening, CLOSING).tolist()
        found = (self.obstacle(joints, each) for each in openings)
        return next((what for what in found if what), None)

    def ways(self, start: Array, there: Array) -> list[list[Array]]:
        """Straight to a posture, or with a detour if something is in the way."""
        return [[start, there], [start, self.robot.home, there]]

    def dips(self, way: Sequence[Array]) -> bool:
        """Whether the hand comes down in between, as it can if the arm swings its elbow. Then it
        would hit what stands there."""
        heights = [self.kinematics.tool(joints).position[2] for joints in _along(way)]
        return min(heights) < min(heights[0], heights[-1]) - DIP

    def detours(self, start: Array, there: Array, gripper: float) -> Iterator[list[Array]]:
        """Ways around whatever is in the way, through postures picked at random near both ends."""
        chance = np.random.default_rng(0)  # so that the same run takes the same way again
        low, high = np.minimum(start, there) - ASIDE, np.maximum(start, there) + ASIDE
        for _ in range(DETOURS):
            way = [start, np.clip(chance.uniform(low, high), *self.robot.limits.T), there]
            if self._is_free([way], gripper):
                yield way

    def _gets_there(self, start: Array, there: Array, gripper: float) -> bool:
        return self._is_free(self.ways(start, there), gripper)

    def _is_free(self, ways: Iterable[Sequence[Array]], gripper: float) -> bool:
        """Whether the arm hits nothing on one of these ways."""
        clear = self._clear(gripper)
        return any(all(clear(joints) for joints in _along(way)) for way in ways)

    def line(
        self,
        start: Array,
        pose: Pose,
        gripper: float,
        *,
        tilt: float | None = None,
        steady: bool = False,
    ) -> list[Array]:
        """Postures along a straight line to a pose. If the hand is `steady`, it doesn't turn over
        on the way to get there."""
        try:
            return self.kinematics.line(
                start,
                pose,
                tilt=self.tilt if tilt is None else tilt,
                turn=TURN,
                clear=self._clear(gripper),
                steady=steady,
            )
        except OutOfReach as error:
            raise Refused("out_of_reach", str(error)) from None

    def way_down(
        self,
        pose: Pose,
        above: float,
        start: Array,
        gripper: float,
        then: float = 0,
        onward: Callable[[Array], object] = lambda there: None,
    ) -> list[Array]:
        """Postures from a point above a pose straight down to it, where the gripper can `then` move
        to another opening. `onward` raises Refused if the arm couldn't go on from there.

        The pose comes first and the way up from it second, because the angle matters where the hand
        closes and not on the way there. An arm with many joints can hold its hand in the same place
        in many ways. From some of them there is no way up, or only one that turns a joint a lot.
        To others the arm can't get from `start` without hitting something, or not home from them.
        """
        ways: dict[bytes, list[Array]] = {}
        far: set[bytes] = set()  # those that the arm can't get to
        blocked: list[OutOfReach] = []
        stuck: list[Refused] = []

        def usable(there: Array) -> bool:
            if self.free_to_move(there, gripper, then):
                return False
            try:
                way = self.kinematics.line(
                    there,
                    pose.moved(z=above),
                    tilt=RELAXED,
                    turn=ANY_TURN,
                    clear=self._clear(gripper),
                )
            except OutOfReach as error:
                blocked.append(error)
                return False
            try:
                onward(there)
            except Refused as error:
                stuck.append(error)
                return False
            ways[there.tobytes()] = way
            home = [way[-1], self.robot.home]
            if not (self._gets_there(start, way[-1], gripper) and self._is_free([home], gripper)):
                far.add(there.tobytes())
                return False
            return _turning(way) <= GENTLE * above

        try:
            up = ways[self._reach(pose, start, usable).tobytes()]
        except Refused:
            if ways:
                up = ways[min(ways, key=lambda each: (each in far, _turning(ways[each])))]
            elif stuck:
                raise stuck[0] from None
            elif blocked:
                raise Refused(
                    "out_of_reach", f"The arm can't come down on it from above. {blocked[0]}"
                ) from None
            else:
                raise
        return up[::-1]

    def grasp(
        self, target: Target, above: float, start: Array, others: Iterable[Target] = ()
    ) -> Grasp:
        """Where this arm's gripper goes to pick something up from the table, coming from above.

        If there is a choice, the fingers stay away from `others`, and the hand is less open if it
        has to. If the arm can't get there, the answer is still where it would have to go.
        """
        if target.shape == "button":
            raise Refused("grasp_missed", "A button can't be picked up. It is there to be pressed.")
        _, width, height = target.size
        opening = self.robot.profile.gripper.max_opening
        if width > opening:
            raise Refused(
                "grasp_missed",
                f"The {target.colour} {target.shape} is {width * 1000:.0f} mm wide, and this "
                f"gripper only opens {opening * 1000:.0f} mm.",
            )
        x, y, z = target.position
        top = z + height / 2
        if self.lowest > top:
            raise Refused(
                "out_of_reach",
                f"This hand can't get lower than {self.lowest * 1000:.0f} mm above the table, and "
                f"the {target.colour} {target.shape} is only {top * 1000:.0f} mm high.",
            )
        tip = max(self.lowest, top - GRIP_DEPTH)
        # One finger of a pivoting gripper can't move, so that one goes beside the thing.
        beside = width / 2 + min((opening - width) / 2, GAP) if self._pivots else 0

        poses = [_pointing_down(x, y, tip, turn, beside) for turn in _turns(target)]
        ways = [(1, 0), (min(1, (width + 2 * GAP) / opening), 0)]
        best, _, (wide, _) = self._easiest(poses, above, start, ways, others)
        return Grasp(pose=best or poses[0], width=width, opening=wide)

    def put_down(
        self,
        held: Held,
        place: tuple[float, float, float],
        turn: float | None,
        start: Array,
        gripper: float,
        others: Iterable[Target] = (),
    ) -> tuple[list[Array], float]:
        """The way down to where the hand can let go, and how far the gripper has to open there.

        `place` is where the middle of the thing's lower side goes, and `turn` the direction of its
        length. Without that, any will do.
        """
        target, tool, around_it = held
        assert tool.rotation is not None  # noqa: S101 - where the tool is always has one
        _, across, _ = frames.matrix(tool.rotation).T
        closing = math.atan2(across[1], across[0])
        # Where it sits in the hand: beside the tool, as the fingers close, and in front of that.
        dx, dy = target.position[0] - tool.position[0], target.position[1] - tool.position[1]
        beside = dx * math.cos(closing) + dy * math.sin(closing)
        ahead = dy * math.cos(closing) - dx * math.sin(closing)
        # Closing has moved it: to the finger that can't move, or into the middle between two.
        most = target.size[1] / 2 if self._pivots else 0
        beside = math.copysign(min(abs(beside), most), beside)

        x, y, surface = place
        height = surface + tool.position[2] - (target.position[2] - target.size[2] / 2) + DROP
        if turn is None:
            turns = [closing + around for around in ALL_AROUND]
        else:
            turns = [turn - target.turn + closing + same for same in _same_again(target)]
        poses = [_pointing_down(x, y, height, each, beside, ahead) for each in turns]
        little = min(1, around_it + LETTING_GO / self.robot.profile.gripper.max_opening)
        ways = [(gripper, 1), (gripper, little)]
        best, way, (_, opening) = self._easiest(poses, HOVER, start, ways, others)
        # If all of them were refused, this is as well, and says why.
        return way if best else self.way_down(poses[0], HOVER, start, gripper, opening), opening

    def push(
        self, target: Target, to: tuple[float, float], start: Array
    ) -> tuple[list[Array], list[Array], float]:
        """The way down behind a thing, the way on from there, and how far the gripper is open."""
        x, y, _ = target.position
        length, width, height = target.size
        distance = math.dist((x, y), to)
        if self.lowest > 0.7 * height + SPARE:
            raise Refused(
                "out_of_reach",
                f"This hand can't get lower than {self.lowest * 1000:.0f} mm above the table, "
                f"which is too high to push the {target.colour} {target.shape}.",
            )
        ahead = ((to[0] - x) / distance, (to[1] - y) / distance)
        angle = math.atan2(ahead[1], ahead[0])
        gap, widest = PUSHING * width, self.robot.profile.gripper.max_opening
        opening = float(np.clip((gap - self._closed_gap) / (widest - self._closed_gap), 0, 1))
        middle = gap / 2 if self._pivots else 0  # between the fingers, seen from the tool
        # It turns until one of its sides lies against the fingers: the one that is nearly there.
        end_on = target.shape == "block" and abs(math.cos(target.turn - angle)) > math.sqrt(0.5)
        half = (length if end_on else width) / 2
        around = math.hypot(length, width) / 2 if target.shape != "ball" else half

        why: Refused | None = None
        # The fingers, as far as they are behind the thing.
        seen = [
            (0, middle + across, self.lowest - up)
            for across in np.linspace(-width / 2, width / 2, 13)
            for up in np.linspace(0.2, 0.9, 4) * height
        ]
        for side in (-1, 1):
            closing = angle - side * math.pi / 2
            front = self.robot.sticks_out(opening, (side, 0, 0), seen)
            try:
                there = _pointing_down(*to, self.lowest, closing, middle)
                begin, end = (
                    there.moved(-back * ahead[0], -back * ahead[1])
                    for back in (distance + around + BEHIND + front, half + front)
                )

                def on(there: Array, end: Pose = end) -> list[Array]:
                    return self.line(there, end, opening, tilt=RELAXED, steady=True)

                down = self.way_down(begin, HOVER, start, opening, opening, on)
                return down, on(down[-1]), opening
            except Refused as error:
                why = why or error
        assert why  # noqa: S101
        raise why

    def press(self, target: Target, depth: float, start: Array) -> list[Array]:
        """The way down to where closed fingers have pressed on it."""
        x, y, z = target.position
        height = z + target.size[2] / 2 - depth + self.robot.fingertips
        poses = [_pointing_down(x, y, height, turn) for turn in ALL_AROUND]
        best, way, _ = self._easiest(poses, HOVER, start, [(0, 0)])
        return way if best else self.way_down(poses[0], HOVER, start, 0)

    def draw(
        self, points: Sequence[tuple[float, float]], pen: float, start: Array, gripper: float
    ) -> tuple[list[Array], list[list[Array]], Kinematics]:
        """The way down to the first point, the strokes from there through all the others, and the
        arm with the tip of the pen as its tool.

        The arm stops where one stroke ends and the next begins, which is at every sharp corner.
        """
        # The tip of the pen is what has to be in place. If the hand leans, it isn't right below.
        tip = Kinematics(self.robot, pen + self.robot.fingertips)
        steering = Planner(self.robot, tip, self.obstacle, self.tilt)
        why: Refused | None = None
        for turn in ALL_AROUND:
            first, *others = (_pointing_down(x, y, 0, turn) for x, y in points)

            def line(there: Array, others: Sequence[Pose] = others) -> list[list[Array]]:
                strokes = [[there]]
                for number, pose in enumerate(others):
                    if number and _is_sharp(points[number - 1 : number + 2]):
                        strokes.append([strokes[-1][-1]])
                    strokes[-1] += steering.line(strokes[-1][-1], pose, gripper, steady=True)[1:]
                return strokes

            try:
                down = steering.way_down(first, HOVER, start, gripper, gripper, line)
                return down, line(down[-1]), tip
            except Refused as error:
                why = why or error
        assert why  # noqa: S101
        raise why

    @functools.cached_property
    def _closed_gap(self) -> float:
        """What is left between the fingers of a closed gripper. Some never touch each other."""
        if self._pivots:
            return 0
        for side in np.arange(0, 0.03, 0.001).tolist():
            if self.robot.sticks_out(0, (1, 0, 0), [(0, side, -up) for up in (0.005, 0.01)]):
                return 2 * float(side)
        return 0

    @property
    def _pivots(self) -> bool:
        return self.robot.profile.gripper.type == "pivot"

    def _easiest(
        self,
        poses: Sequence[Pose],
        above: float,
        start: Array,
        openings: Sequence[tuple[float, float]],
        others: Iterable[Target] = (),
    ) -> tuple[Pose | None, list[Array], tuple[float, float]]:
        """The pose for which the arm has to move least, the way down to it, and how far the gripper
        is open on that way and then. None if there is no way down to any.

        `openings` begins with the best. The next one is only for where a finger would come down on
        `others`, or where there is no way down.
        """
        found: tuple[Pose | None, list[Array], tuple[float, float]] = None, [], openings[-1]
        for gripper, then in openings:
            free: list[tuple[tuple[bool, float], Pose, list[Array]]] = []
            for pose in poses:
                try:
                    way = self.way_down(pose, above, start, gripper, then)
                except Refused:
                    continue
                crowded = any(self._crowds(pose, max(gripper, then), other) for other in others)
                free.append(((crowded, float(np.abs(way[0] - start).max())), pose, way))
            if free:
                (crowded, _), pose, way = min(free, key=lambda option: option[0])
                found = pose, way, (gripper, then)
                if not crowded:
                    break
        return found

    def _crowds(self, pose: Pose, opening: float, other: Target) -> bool:
        """Whether the fingers come close to this thing when they are that far open."""
        assert pose.rotation is not None  # noqa: S101
        across = frames.matrix(pose.rotation)[:2, 1]
        wide = opening * self.robot.profile.gripper.max_opening
        first, last = (0, wide) if self._pivots else (-wide / 2, wide / 2)
        away = np.array(other.position[:2]) - pose.position[:2]
        nearest = np.clip(away @ across, first, last)
        room = NEIGHBOUR + max(other.size[:2]) / 2
        return bool(np.linalg.norm(away - nearest * across) < room)

    def _clear(self, gripper: float) -> Callable[[Array], bool]:
        return lambda joints: self.obstacle(joints, gripper) is None


def _along(way: Sequence[Array]) -> Iterator[Array]:
    """Postures on this way that are close enough to each other to miss nothing."""
    for before, after in itertools.pairwise(way):
        count = math.ceil(np.abs(after - before).max() / LOOK) + 1
        yield from np.linspace(before, after, count)


def _turning(way: list[Array]) -> float:
    """How far the busiest joint turns on this way, in radians."""
    return float(np.abs(np.diff(way, axis=0)).sum(axis=0).max())


def _turns(target: Target) -> tuple[float, ...]:
    """The directions in which two fingers can close on it."""
    if target.shape == "ball":  # seen from the arm, it can be held from any side
        across = math.atan2(target.position[1], target.position[0])
    else:
        across = target.turn + math.pi / 2  # so a block is held across it, never along it
    return tuple(across + turn for turn in _same_again(target))


def _same_again(target: Target) -> tuple[float, ...]:
    """How far it can be turned and look the same."""
    if target.shape == "cube":
        return ALL_AROUND[:4]
    return ALL_AROUND[:3:2] if target.shape == "block" else ALL_AROUND


def _is_sharp(corner: Sequence[tuple[float, float]]) -> bool:
    before, after = np.diff(np.array(corner), axis=0)
    return bool(before @ after < math.cos(SHARP) * np.linalg.norm(before) * np.linalg.norm(after))


def _pointing_down(
    x: float, y: float, z: float, turn: float, beside: float = 0, ahead: float = 0
) -> Pose:
    """A hand whose fingers close in the direction `turn`, with this point not under its middle but
    `beside` it in that direction, and `ahead` a quarter turn to the left of that."""
    c, s = math.cos(turn), math.sin(turn)
    return Pose(
        position=(x - beside * c + ahead * s, y - beside * s - ahead * c, z),
        rotation=frames.pointing_down(turn),
    )
