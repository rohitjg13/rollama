from ropaca.objects import COLOURS
from ropaca.sdk import World, scene


@scene
def pen_in_the_hand(world: World, shape: str, speed: float) -> None:
    """Nothing on the table. The hand holds a pen that sticks out 4 cm."""
    world.give_pen(world.random.choice(COLOURS))
