from ropaca.sdk import World, scene


@scene
def mixed_up(world: World) -> None:
    for colour in ("red", "red", "blue", "blue"):
        world.place(f"{colour} cube")
    if all((cube.position[1] > 0) == (cube.colour == "red") for cube in world.objects):
        # By chance, nothing is left to do. So a red and a blue one change places.
        red, blue = world.objects[0], world.objects[2]
        world.objects[0] = red.model_copy(update={"position": blue.position, "turn": blue.turn})
        world.objects[2] = blue.model_copy(update={"position": red.position, "turn": red.turn})
