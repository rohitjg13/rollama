"""The things ropaca can recognise and simulate, and the words for them.

One list, used by the vision code, the simulated scenes and the error messages.
"""

import re
from typing import Literal, NamedTuple, get_args

Colour = Literal["red", "orange", "yellow", "green", "blue", "purple"]
Shape = Literal["cube", "block", "ball", "button"]

COLOURS: tuple[Colour, ...] = get_args(Colour)
SHAPES: tuple[Shape, ...] = get_args(Shape)

# How long, wide and high each is, if it is 1 wide. A block lies flat, and a button is round.
SIDES: dict[Shape, tuple[float, float, float]] = {
    "cube": (1, 1, 1),
    "block": (2, 1, 1),
    "ball": (1, 1, 1),
    "button": (1, 1, 0.5),
}


class Thing(NamedTuple):
    colour: Colour
    shape: Shape

    def __str__(self) -> str:
        return f"{self.colour} {self.shape}"


class UnknownThing(ValueError):
    """The words don't describe anything ropaca can recognise."""


def parse(words: str) -> Thing:
    """Read a description such as `red cube` or `the blue ball`."""
    found = re.findall(r"[a-z]+", words.lower())
    colours = [colour for colour in COLOURS if colour in found]
    shapes = [shape for shape in SHAPES if shape in found or f"{shape}s" in found]
    extra = set(found) - set(colours) - {"a", "an", "the", *shapes, *(f"{s}s" for s in shapes)}
    if len(colours) != 1 or len(shapes) != 1 or extra:
        raise UnknownThing(
            f'I can\'t look for "{words}" yet. Use one colour ({", ".join(COLOURS)}) and one shape '
            f'({", ".join(SHAPES)}), such as "red cube".'
        )
    return Thing(colours[0], shapes[0])
