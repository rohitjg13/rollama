from ropaca.sdk import World, scene


@scene
def table(world: World) -> None:
    world.place("red cube", size=0.025)
