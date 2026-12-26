"""Says in plain language what a skill just did."""

import math
from typing import Any

from rollama import objects, protocol


def tell(request: protocol.Request[Any], answer: Any, before: protocol.Vector) -> str | None:
    """One sentence, or None if it isn't worth one. `before` is where the tool was."""
    match request:
        case protocol.Find():
            return _found(request.description, answer)
        case protocol.CanReach() if not answer:
            return "Found out that the arm can't work there."
        case protocol.Move():
            return _moved(request, before)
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


def _found(description: str, targets: tuple[protocol.Target, ...]) -> str:
    thing = objects.parse(description)
    if not targets:
        return f"Saw no {thing}."
    where = f"{math.hypot(*targets[0].position[:2]) * 100:.0f} cm from the arm"
    if len(targets) > 1:
        return f"Saw {len(targets)} {thing}s, the nearest {where}."
    return f"Saw {'an' if thing.colour == 'orange' else 'a'} {thing}, {where}."
