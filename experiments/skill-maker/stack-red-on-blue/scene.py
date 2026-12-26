from ropaca.sdk import World, scene


@scene
def two_cubes(world: World) -> None:
    world.place("red cube")
    world.place("blue cube")
