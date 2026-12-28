from ropaca.objects import COLOURS
from ropaca.sdk import World, scene


@scene
def cluttered_table(world: World, top: str, bottom: str, speed: float) -> None:
    """The two cubes, and up to two others that are only in the way."""
    for cube in (top, bottom):
        world.place(cube, size=world.random.uniform(0.022, 0.028))
    others = [colour for colour in COLOURS if f"{colour} cube" not in (top, bottom)]
    for colour in world.random.sample(others, k=world.random.randint(0, 2)):
        world.place(f"{colour} cube", size=world.random.uniform(0.022, 0.028))
