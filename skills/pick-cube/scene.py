from rollama.objects import COLOURS
from rollama.sdk import World, scene


@scene
def cluttered_table(world: World, object: str, speed: float) -> None:
    """The thing to pick up, and up to two other cubes that have to stay where they are."""
    world.place(object, size=world.random.uniform(0.022, 0.028))
    others = [colour for colour in COLOURS if colour not in object]
    for colour in world.random.sample(others, k=world.random.randint(0, 2)):
        world.place(f"{colour} cube", size=world.random.uniform(0.022, 0.028))
