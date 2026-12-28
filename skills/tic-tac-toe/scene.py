import math

from ropaca.sdk import World, scene

# Beside the board, forward and to the left. The middle one is out of line, or they would already
# be three in a row.
PLACES = ((0.17, 0.125), (0.225, 0.155), (0.275, 0.125))


@scene
def before_the_game(world: World, player: str, opponent: str, speed: float) -> None:
    """Three cubes for each side, and an empty board between them."""
    for cube, side in ((player, 1), (opponent, -1)):
        for x, y in PLACES:
            off_x, off_y = (world.random.uniform(-0.006, 0.006) for _ in range(2))
            world.place(
                cube,
                size=world.random.uniform(0.022, 0.025),
                at=(x + off_x, side * y + off_y),
                turn=world.random.uniform(-math.pi, math.pi),
            )
