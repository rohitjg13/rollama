from ropaca.objects import COLOURS
from ropaca.sdk import World, scene


@scene
def some_buttons(world: World, button: str, speed: float) -> None:
    """The button to press, and one to three in other colours that nobody may press."""
    others = [f"{colour} button" for colour in COLOURS if colour not in button]
    buttons = [button, *world.random.sample(others, k=world.random.randint(1, 3))]
    world.random.shuffle(buttons)
    for each in buttons:
        world.place(each, size=world.random.uniform(0.03, 0.04))
