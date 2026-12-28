from ropaca.objects import COLOURS
from ropaca.sdk import World, scene


@scene
def mixed_cubes(world: World, left: str, right: str, speed: float) -> None:
    """Up to two cubes for each side, anywhere, and sometimes one that belongs nowhere."""
    lefts, rights = world.random.choice([(1, 1), (2, 1), (1, 2), (2, 2), (2, 0), (0, 2)])
    cubes = [left] * lefts + [right] * rights
    if world.random.random() < 0.5:
        others = [colour for colour in COLOURS if f"{colour} cube" not in (left, right)]
        cubes.append(f"{world.random.choice(others)} cube")
    world.random.shuffle(cubes)
    for cube in cubes:
        world.place(cube, size=world.random.uniform(0.022, 0.028))
