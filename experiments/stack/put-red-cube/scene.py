from ropaca.objects import COLOURS
from ropaca.sdk import World, scene

THERE = 0.22, 0.11


@scene
def cluttered_table(world: World, speed: float) -> None:
    """The red cube, and up to two others that are only in the way. The area is empty."""
    world.keep_free(THERE)
    world.place("red cube", size=world.random.uniform(0.022, 0.028))
    others = [colour for colour in COLOURS if colour != "red"]
    for colour in world.random.sample(others, k=world.random.randint(0, 2)):
        world.place(f"{colour} cube", size=world.random.uniform(0.022, 0.028))
