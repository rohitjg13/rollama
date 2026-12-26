"""The things rollama can recognise and simulate, and the words for them.

One list, used by the vision code, the simulated scenes and the error messages.
"""

import re
from typing import Literal, NamedTuple, get_args

Colour = Literal["red", "orange", "yellow", "green", "blue", "purple"]
Shape = Literal["cube", "block", "ball"]

COLOURS: tuple[Colour, ...] = get_args(Colour)
SHAPES: tuple[Shape, ...] = get_args(Shape)

# A block lies flat and is twice as long as it is wide and tall.
BLOCK_LENGTH = 2.0


class Thing(NamedTuple):
    colour: Colour
    shape: Shape

    def __str__(self) -> str:
        return f"{self.colour} {self.shape}"


class UnknownThing(ValueError):
    """The words don't describe anything rollama can recognise."""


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
