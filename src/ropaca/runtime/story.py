"""Says in plain language what a skill just did."""

import itertools
import math
from collections.abc import Mapping, Sequence
from typing import Any

from ropaca import objects, protocol

# Metres. A thing that is this close to where it was hasn't gone anywhere.
STILL = 0.003


def tell(request: protocol.Request[Any], answer: Any, before: protocol.Vector) -> str | None:
    """One sentence, or None if it isn't worth one. `before` is where the tool was."""
    match request:
        case protocol.Find():
            return _found(request.description, answer)
        case protocol.CanReach() if not answer:
            return "Found out that the arm can't work there."
        case protocol.Move():
            return _moved(request, before)
        case protocol.PutDown():
            on = f", {request.height * 1000:.0f} mm above the table" if request.height else ""
            return f"Put it down {_away((request.x, request.y))}{on}."
        case protocol.Push():
            thing = f"{request.target.colour} {request.target.shape}"
            return f"Pushed the {thing} to a place {_away((request.x, request.y))}."
        case protocol.Press():
            return f"Pressed the {request.target.colour} {request.target.shape}."
        case protocol.Draw():
            length = sum(itertools.starmap(math.dist, itertools.pairwise(request.points)))
            return f"Moved the pen along a line of {length * 100:.0f} cm."
        case protocol.GoHome():
            return "Went home."
        case protocol.SetGripper():
            if request.opening in (0, 1):
                return "Opened the gripper." if request.opening else "Closed the gripper."
            return f"Moved the fingers until the gripper was {request.opening:.0%} open."
        case protocol.IsHolding():
            return {
                True: "Felt that it is holding something.",
                False: "Felt that the gripper is empty.",
                None: "Couldn't feel whether it is holding something.",
            }[answer]
        case protocol.Wait():
            return f"Waited {request.seconds:g} seconds."
        case protocol.Log():
            return f"The skill says: {request.text}"
    return None


def _moved(move: protocol.Move, before: protocol.Vector) -> str:
    if move.above:
        return "Moved above it."
    distance = math.dist(before, move.pose.position)
    rise = move.pose.position[2] - before[2]
    straight = move.straight and abs(rise) > 0.9 * distance
    way = (" straight up" if rise > 0 else " straight down") if straight else ""
    return f"Moved {distance * 100:.0f} cm{way}."


def _away(place: Sequence[float]) -> str:
    return f"{math.hypot(*place[:2]) * 100:.0f} cm from the arm"


def _found(description: str, targets: tuple[protocol.Target, ...]) -> str:
    thing = objects.parse(description)
    if not targets:
        return f"Saw no {thing}."
    where = _away(targets[0].position)
    if len(targets) > 1:
        return f"Saw {len(targets)} {thing}s, the nearest {where}."
    return f"Saw {'an' if thing.colour == 'orange' else 'a'} {thing}, {where}."


def where_things_are(
    before: Sequence[protocol.SceneObject], now: Mapping[str, protocol.Pose]
) -> str:
    """In the millimetres that a manifest uses, so that a mistake is easy to see. Only a simulation
    can know this."""
    sentences = []
    for thing in before:
        if thing.name not in now or thing.shape == "button":
            continue
        x, y, z = (round(1000 * value) for value in now[thing.name].position)
        what, old = f"The {thing.colour} {thing.shape}", thing.position
        if math.dist(old, now[thing.name].position) < STILL:
            sentences.append(f"{what} is still at x {x}, y {y} mm.")
        else:
            began = f"x {1000 * old[0]:.0f}, y {1000 * old[1]:.0f}"
            sentences.append(f"{what} went from {began} to x {x}, y {y}, z {z} mm.")
    return " ".join(sentences)
