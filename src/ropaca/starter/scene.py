"""What lies on the table in simulation. Every run gets a new table."""

from ropaca.sdk import World, scene


@scene
def table(world: World) -> None:
    world.place("red cube")
