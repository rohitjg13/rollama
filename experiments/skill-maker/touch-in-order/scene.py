from ropaca.sdk import World, scene


@scene
def three_cubes(world: World) -> None:
    for colour in ("blue", "red", "green"):
        world.place(f"{colour} cube")
