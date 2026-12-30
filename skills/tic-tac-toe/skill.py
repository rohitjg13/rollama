"""Tic-tac-toe with three cubes each. Once all are on the board, a move takes one of your own to
another free square, so that a game never ends in a draw."""

import itertools
import math
import random

from ropaca.sdk import Context, Refused, Result, Target, skill

type Place = tuple[float, float]
type Move = tuple[Place, Place]  # from where to where

BOARD = [(x, y) for x in (0.17, 0.23, 0.29) for y in (0.06, 0.0, -0.06)]  # metres
ROWS = [(0, 1, 2), (3, 4, 5), (6, 7, 8), (0, 3, 6), (1, 4, 7), (2, 5, 8), (0, 4, 8), (2, 4, 6)]
WINNING = [{BOARD[square] for square in row} for row in ROWS]
# Metres from the middle of a square: good enough for a move, and surely the cube that was meant.
EXACT, NEAR = 0.009, 0.03
# How far the winner's middle cube may be from halfway between the other two.
IN_LINE = 0.006


def won(cubes: set[Place]) -> bool:
    return cubes in WINNING


def moves(mine: set[Place], other: set[Place]) -> list[Move]:
    """Everything that this side may do. Its cubes beside the board come first."""
    beside = sorted(mine - set(BOARD))[:1]
    free = [square for square in BOARD if square not in mine and square not in other]
    return list(itertools.product(beside or sorted(mine), free))


def worth(mine: set[Place], other: set[Place], ahead: int) -> float:
    """How good it is for the side that is about to move, if both think this many moves ahead."""
    if won(other):
        return -1
    if not ahead:
        return 0
    return max(-0.9 * worth(other, mine - {a} | {b}, ahead - 1) for a, b in moves(mine, other))


def best(mine: set[Place], other: set[Place]) -> list[Move]:
    """All moves, and the best one first."""

    def good(move: Move) -> tuple[float, float]:
        start, to = move
        return -worth(other, mine - {start} | {to}, 3), -math.dist(to, BOARD[4])

    return sorted(moves(mine, other), key=good, reverse=True)


def carry(
    ctx: Context, thing: str, other: str, start: Place, to: Place, speed: float, exact: float
) -> bool:
    """Whether it is there in the end, as far as the camera can tell."""
    put = False
    for _ in range(3):
        ctx.vision.find_all(other)  # the hand only keeps clear of what this has looked for
        cubes = ctx.vision.find_all(thing)
        if any(math.dist(cube.position[:2], to) < exact for cube in cubes):
            return True

        def away(cube: Target) -> float:
            return min(math.dist(cube.position[:2], place) for place in (start, to))

        cube = min(cubes, key=away, default=None)
        if cube is None or away(cube) > NEAR:
            return put  # if it is there, another one hides it from the camera
        try:
            grasp = ctx.grasp.top_down(cube)
            ctx.gripper.open()
            ctx.arm.move_above(grasp, speed=speed)
            ctx.arm.move_to(grasp, speed=speed / 2)
            ctx.gripper.close()
            if ctx.gripper.is_holding() is not False:  # None means that this arm can't tell
                ctx.arm.put_down(to, speed=speed)
                put = True
        except Refused as refused:
            ctx.log(f"I try again, because of this: {refused}")
        ctx.arm.home(speed=speed)  # out of the camera's way
    return put


def straighten(ctx: Context, thing: str, other: str, row: set[Place], speed: float) -> None:
    """The camera sees everything off by the same few millimetres. So it can't tell exactly where a
    cube is, but it can tell whether three of them are in line."""
    cubes = [cube.position[:2] for cube in ctx.vision.find_all(thing)]
    if len(cubes) != 3:
        return

    def at(square: Place) -> Place:
        return min(cubes, key=lambda cube: math.dist(cube, square))

    first, middle, last = map(at, sorted(row))
    halfway = ((first[0] + last[0]) / 2, (first[1] + last[1]) / 2)
    carry(ctx, thing, other, middle, halfway, speed, IN_LINE)


@skill
def tic_tac_toe(ctx: Context, player: str, opponent: str, speed: float) -> Result:
    if player == opponent:
        return ctx.fail("object_not_found", "The two sides need different colours.")
    cubes: dict[str, set[Place]] = {}
    for thing in (player, opponent):
        cubes[thing] = {cube.position[:2] for cube in ctx.vision.find_all(thing)}
        if (seen := len(cubes[thing])) != 3:
            return ctx.fail("object_not_found", f"I see {seen} of the {thing}, and need three.")
    # The same table gives the same game again.
    chance = random.Random(str(sorted(cubes[opponent])))  # noqa: S311 - it is only a game

    for thing, other in itertools.cycle([(player, opponent), (opponent, player)]):
        mine, theirs = cubes[thing], cubes[other]
        ideas = best(mine, theirs) if thing == player else moves(mine, theirs)
        if thing != player:
            chance.shuffle(ideas)
        # If the arm can't get at a cube, or another one hides it, there may be a way without it.
        beside = sorted(mine - set(BOARD))
        for start, to in ((start, to) for first, to in ideas[:4] for start in (beside or [first])):
            if carry(ctx, thing, other, start, to, speed, EXACT):
                break
        else:
            return ctx.fail("grasp_missed", f"I can't move any {thing} to where it should go.")
        ctx.log(f"The {thing} went to square {BOARD.index(to) + 1}.")
        cubes[thing] = mine - {start} | {to}
        if won(cubes[thing]):
            ctx.log(f"The {thing}s have won.")
            straighten(ctx, thing, other, cubes[thing], speed)
            break
    return ctx.check_success()
