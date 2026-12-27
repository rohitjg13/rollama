"""Whether a run worked. A skill's manifest names one of these checks, and says what it is about.

In a simulation they go by where things really are, which a skill never gets to know. On a real arm,
someone who watches has to say it, and `meaning` tells them what to look for.
"""

import itertools
from collections.abc import Mapping, Sequence
from typing import NamedTuple

import numpy as np

from ropaca import frames
from ropaca.objects import Thing, parse
from ropaca.protocol import ParamValue, Pose, Result, Vector
from ropaca.schemas.skill import (
    Area,
    ButtonsPressed,
    LinesDrawn,
    ObjectInArea,
    ObjectLifted,
    ObjectsInRow,
    ObjectsStacked,
    ObjectsTouched,
    Success,
)
from ropaca.types import Array

# Metres. How much higher than before a thing has to be, to count as lifted.
LIFTED = 0.03
# How far something may be from the height at which it rests on the table, or on another thing.
FLAT = 0.003
# A row: how crooked it may be, and how far apart the middles of two neighbours.
STRAIGHT, TOGETHER = 0.010, 0.12

CORNERS: Array = np.array(list(itertools.product((-0.5, 0.5), repeat=3)))


class Known(NamedTuple):
    """One of the things on the table, as it really is."""

    thing: Thing
    size: Vector
    before: Vector  # where it was when the run began
    now: Pose
    touched: bool = False  # whether the arm touches it now

    @property
    def place(self) -> Array:
        return np.array(self.now.position)

    @property
    def ends(self) -> tuple[Array, Array]:
        """The lowest and the highest x, y and z that it takes up."""
        if self.thing.shape == "ball":
            return self.place - np.array(self.size) / 2, self.place + np.array(self.size) / 2
        turn = frames.matrix(self.now.rotation or (1, 0, 0, 0))
        corners = self.place + CORNERS * self.size @ turn.T
        return corners.min(axis=0), corners.max(axis=0)

    def rests_at(self, height: float) -> bool:
        return bool(abs(self.ends[0][2] - height) < FLAT)

    def rests_on(self, other: "Known") -> bool:
        aside = np.linalg.norm((self.place - other.place)[:2])
        return self.rests_at(other.ends[1][2]) and bool(aside < min(other.size[:2]) / 2)


def meant(words: str, params: Mapping[str, ParamValue]) -> Thing:
    """The thing that a check names, or that the user named with an option. Raises UnknownThing."""
    return parse(str(params[words.strip("{}")]) if words.startswith("{") else words)


def lines(success: LinesDrawn, params: Mapping[str, ParamValue]) -> tuple[str, list[Array]]:
    """The name of the right drawing, and its lines in metres."""
    name = success.drawing or next(iter(success.drawings))
    if name.startswith("{"):
        name = str(params[name.strip("{}")])
    return name, [np.array(line) / 1000 for line in success.drawings[name]]


def judge(
    success: Success,
    params: Mapping[str, ParamValue],
    known: Sequence[Known],
    touched: Sequence[Thing] = (),
    pressed: Sequence[Thing] = (),
    drawn: Sequence[tuple[float, float]] = (),
) -> Result:
    """`touched` is what the arm touched, in the order of the first time, and `pressed` is every
    time that a button went down. `drawn` is where the pen was on the table. Raises UnknownThing."""

    def thing(words: str) -> Thing:
        return meant(words, params)

    match success:
        case ObjectLifted():
            return _lifted(known, thing(success.object))
        case ObjectInArea():
            areas = {thing(name): area for name, area in success.areas.items()}
            why = _in_area(known, areas, success.some_may_be_missing)
        case ObjectsStacked():
            why = _stacked(known, [thing(name) for name in success.order])
        case ObjectsInRow():
            why = _in_a_row(known, [thing(name) for name in success.objects])
        case ObjectsTouched():
            why = _in_order("touched", touched, [thing(name) for name in success.order])
        case ButtonsPressed():
            why = _in_order("pressed", pressed, [thing(name) for name in success.order])
        case LinesDrawn():
            why = _drawn(np.array(drawn), *lines(success, params), success.within_mm)
        case _:
            why = ""
    return Result(success=not why, message=why)


def _lifted(known: Sequence[Known], wanted: Thing) -> Result:
    for each in known:
        height = each.now.position[2] - each.before[2]
        if height > LIFTED and each.touched and each.thing == wanted:
            return Result(success=True, message=f"The {each.thing} is {height * 100:.0f} cm up.")
    return Result(success=False, message=f"The {wanted} is still on the table.")


def _in_area(known: Sequence[Known], areas: Mapping[Thing, Area], some_may_be_missing: bool) -> str:
    # `known` has everything that was there at the start, so nothing can go missing on the way.
    if some_may_be_missing and not any(each.thing in areas for each in known):
        return "None of the things to look for was there."
    for thing, area in areas.items():
        mine = [each for each in known if each.thing == thing]
        if not mine and not some_may_be_missing:
            return f"There is no {thing} on the table."
        for each in mine:
            if each.touched:
                return f"The arm still touches the {thing}."
            if not each.rests_at(0):
                return f"The {thing} isn't on the table."
            low, high = (1000 * end[:2] for end in each.ends)
            (near, far), (right, left) = area.x_mm, area.y_mm
            if (low < (near, right)).any() or (high > (far, left)).any():
                return f"The {thing} isn't completely in its area."
    return ""


def _stacked(known: Sequence[Known], order: Sequence[Thing]) -> str:
    if any(each.touched for each in known if each.thing in order):
        return "The arm still touches the stack."

    def goes_on(stack: tuple[Known, ...]) -> bool:
        if len(stack) == len(order):
            return True
        return any(
            goes_on((*stack, each))
            for each in known
            if each.thing == order[len(stack)]
            and each not in stack
            and (each.rests_on(stack[-1]) if stack else each.rests_at(0))
        )

    if goes_on(()):
        return ""
    return f"There is no stack of {_listed(order, 'and then')}, from the bottom up."


def _in_a_row(known: Sequence[Known], things: Sequence[Thing]) -> str:
    row = [each for each in known if each.thing in things]
    if sorted(each.thing for each in row) != sorted(things):
        return f"The row should have {_listed(things, 'and')} in it, and no more of them."
    if any(each.touched for each in row):
        return "The arm still touches one of them."
    if not all(each.rests_at(0) for each in row):
        return "Not all of them are on the table."
    places = [each.place[:2] for each in row]
    # The two that are furthest apart are the ends.
    start, end = max(itertools.combinations(places, 2), key=lambda ends: _apart(*ends))
    along = (end - start) / max(_apart(start, end), 1e-9)
    if any(abs(along[0] * y - along[1] * x) > STRAIGHT for x, y in np.array(places) - start):
        return "They aren't in a straight line."
    way = sorted(float((place - start) @ along) for place in places)
    if max(after - before for before, after in itertools.pairwise(way)) > TOGETHER:
        return "They are too far apart to be a row."
    return ""


def _in_order(verb: str, done: Sequence[Thing], order: Sequence[Thing]) -> str:
    return (
        "" if list(done) == list(order) else f"The arm {verb} {_listed(done, 'then') or 'nothing'}."
    )


def _drawn(drawn: Array, name: str, wanted: list[Array], within_mm: float) -> str:
    if not len(drawn):
        return "Nothing was drawn."
    off = np.min([_from_line(drawn, line) for line in wanted], axis=0).max() * 1000
    if off > within_mm:
        away = f"{off:.0f}" if off > 5 else f"{off:.1f}"
        return f"There is a line {away} mm away from where the {name} should be."
    # The other way round: how far each millimetre of what should be there is from what is.
    missing = max(
        np.linalg.norm(point - drawn, axis=1).min()
        for line in wanted
        for start, end in itertools.pairwise(line)
        for point in np.linspace(start, end, max(2, round(_apart(start, end) * 1000)))
    )
    return f"A part of the {name} is missing." if missing * 1000 > within_mm else ""


def _from_line(points: Array, line: Array) -> Array:
    """How far each point is from the nearest place on a line of several parts."""
    starts, ways = line[:-1], np.diff(line, axis=0)
    away = points[:, None] - starts
    along = (away * ways).sum(axis=2) / np.maximum((ways**2).sum(axis=1), 1e-12)
    off: Array = np.linalg.norm(away - along.clip(0, 1)[..., None] * ways, axis=2).min(axis=1)
    return off


def _apart(one: Array, other: Array) -> float:
    return float(np.linalg.norm(one - other))


def _listed(things: Sequence[Thing], word: str) -> str:
    return f", {word} ".join(f"the {thing}" for thing in things)


def meaning(success: Success, params: Mapping[str, ParamValue]) -> str:
    """What has to be so in the end, as the end of a sentence. Raises UnknownThing."""

    def the(words: str) -> str:
        return f"the {meant(words, params)}"

    def listed(names: Sequence[str], word: str) -> str:
        return _listed([meant(name, params) for name in names], word)

    match success:
        case ObjectLifted():
            return f"the arm holds {the(success.object)} up"
        case ObjectInArea():
            every = " and ".join(
                f"every {meant(name, params)} lies completely in the area {_measured(area)}"
                for name, area in success.areas.items()
            )
            if success.some_may_be_missing:
                every += ". Some of these may be missing from the start, but not all"
            return every
        case ObjectsStacked():
            return f"there is a stack of {listed(success.order, 'and then')}, from the bottom up"
        case ObjectsInRow():
            return (
                f"{listed(success.objects, 'and')} lie in a straight line, no more than "
                f"{TOGETHER * 100:.0f} cm from one to the next"
            )
        case ObjectsTouched():
            return f"the arm touched {listed(success.order, 'then')}, and nothing else"
        case ButtonsPressed():
            return f"the arm pressed {listed(success.order, 'then')}, and nothing else"
        case LinesDrawn():
            name, parts = lines(success, params)
            count = "one line" if len(parts) == 1 else f"{len(parts)} lines"
            return (
                f"the {name} is drawn on the table as {count}, at most {success.within_mm:g} mm "
                "away from where it should be, and nothing else is"
            )
    return "the skill ran to its end"


def _measured(area: Area) -> str:
    """As someone can measure it with a ruler."""
    (near, far), (right, left) = area.x_mm, area.y_mm
    if right >= 0:
        side = f"{right / 10:g} to {left / 10:g} cm to its left"
    elif left <= 0:
        side = f"{-left / 10:g} to {-right / 10:g} cm to its right"
    else:
        side = f"from {-right / 10:g} cm to its right to {left / 10:g} cm to its left"
    return f"{near / 10:g} to {far / 10:g} cm in front of the middle of the arm's base, and {side}"
