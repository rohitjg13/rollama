import math

from ropaca.sdk import Context, Result, skill

type Points = list[tuple[float, float]]

# Millimetres, forward from the middle of the arm's base and to its left.
MIDDLE = 230


def around(corners: int, radius: float = 35, step: int = 1) -> Points:
    """Points on a circle and back to the first, which is the farthest from the arm."""
    turns = [2 * math.pi * step * i / corners for i in range(corners + 1)]
    return [(MIDDLE + radius * math.cos(turn), radius * math.sin(turn)) for turn in turns]


def heart() -> Points:
    points = []
    for i in range(41):
        t = 2 * math.pi * i / 40
        up = 13 * math.cos(t) - 5 * math.cos(2 * t) - 2 * math.cos(3 * t) - math.cos(4 * t)
        points.append((MIDDLE + 5 + 2 * up, -32 * math.sin(t) ** 3))
    return points


# Each is one line, as a person would draw it without lifting the pen. skill.yaml has the same
# lines, because the check needs them.
SHAPES: dict[str, Points] = {
    "triangle": around(3),
    "square": [(205, -25), (255, -25), (255, 25), (205, 25), (205, -25)],
    "pentagon": around(5),
    "hexagon": around(6),
    "circle": around(36),
    "star": around(5, step=2),
    "house": [
        (200, -25), (240, -25), (265, 0), (240, 25), (200, 25), (200, -25), (240, 25), (240, -25),
        (200, 25),
    ],
    "heart": heart(),
}  # fmt: skip


@skill
def draw_shape(ctx: Context, shape: str, speed: float) -> Result:
    ctx.arm.draw([(x / 1000, y / 1000) for x, y in SHAPES[shape]], speed=speed)
    ctx.arm.home()
    return ctx.check_success()
