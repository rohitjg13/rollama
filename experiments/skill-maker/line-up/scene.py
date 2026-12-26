import math

from ropaca.sdk import World, scene


@scene
def not_in_a_row(world: World) -> None:
    red, green = world.place("red cube").position, world.place("green cube").position
    off = 0.0
    while off < 0.03:  # from the line through the other two
        del world.objects[2:]
        blue = world.place("blue cube").position
        across = (green[0] - red[0]) * (blue[1] - red[1]) - (green[1] - red[1]) * (blue[0] - red[0])
        off = abs(across) / math.dist(red, green)
