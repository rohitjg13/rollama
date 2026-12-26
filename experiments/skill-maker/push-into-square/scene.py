from ropaca.sdk import World, scene

# The marked square: 10 cm wide, 20 cm in front of the arm and 10 cm to the left.
X, Y, HALF = 0.20, 0.10, 0.05


@scene
def outside_the_square(world: World) -> None:
    x, y = X, Y
    while max(abs(x - X), abs(y - Y)) < HALF:
        world.objects.clear()
        x, y, _ = world.place("red cube").position
