import math

from ropaca.sdk import Context, Refused, Result, Target, skill

type Place = tuple[float, float]

COLOURS = ("red", "orange", "yellow", "green", "blue", "purple")

# Metres. The left area in skill.yaml, and places that are far enough from its edges. What is in
# the way and belongs to neither side goes to the middle.
NEAR, FAR, INNER, OUTER = 0.16, 0.28, 0.06, 0.16
PLACES = [(x / 1000, y / 1000) for x in range(190, 251, 10) for y in range(130, 89, -10)]
MIDDLE = [(x / 1000, y / 1000) for x in range(190, 271, 10) for y in range(-20, 21, 10)]
APART = 0.045  # from the middle of one cube to that of the next, or a finger hits it


def is_there(cube: Target, side: int, filled: list[Place]) -> bool:
    """Whether all of it is in its area. The camera can be a centimetre off, but where the arm has
    put something down itself, it needn't be so careful."""
    mine = any(math.dist(cube.position[:2], place) < 0.02 for place in filled)
    x, y = cube.position[0], side * cube.position[1]
    turned = abs(math.cos(cube.turn)) + abs(math.sin(cube.turn))
    room = cube.size[0] / 2 * turned + (0.003 if mine else 0.01)
    return NEAR + room < x < FAR - room and INNER + room < y < OUTER - room


def roomiest(places: list[Place], taken: list[Place]) -> Place | None:
    """The one that is farthest from everything else, if that is far enough."""

    def room(place: Place) -> float:
        return min((math.dist(place, each) for each in taken), default=1)

    best = max(places, key=room)
    return best if room(best) > APART else None


@skill
def sort_by_colour(ctx: Context, left: str, right: str, speed: float) -> Result:
    if left == right:
        return ctx.fail("object_not_found", f"A {left} can't belong on both sides.")

    filled: list[Place] = []  # one cube can hide another from the camera, so remember them
    for _ in range(14):
        cubes = [each for colour in COLOURS for each in ctx.vision.find_all(f"{colour} cube")]
        sides = [{left: 1, right: -1}.get(f"{cube.colour} cube", 0) for cube in cubes]
        if not any(sides) and not filled:
            return ctx.fail("object_not_found", f"I can't see a {left} or a {right}.")
        astray, in_the_way, there = [], [], []
        for cube, side in zip(cubes, sides, strict=True):
            places = [(x, side * y) for x, y in PLACES] if side else MIDDLE
            if side:
                (there if is_there(cube, side, filled) else astray).append((cube, places))
            elif abs(cube.position[1]) > INNER / 2:
                in_the_way.append((cube, places))
        if not astray:
            break

        # If there is no room for any of them, something else has to move first. That can also be
        # one that is right in the middle of its area.
        for cube, places in astray + in_the_way + there:
            others = [each.position[:2] for each in cubes if each != cube]
            kept = [each for each in filled if math.dist(each, cube.position[:2]) > APART / 2]
            if place := roomiest(places, others + kept):
                break
        else:
            return ctx.fail("collision_risk", "The cubes lie too close together to move one.")

        try:
            grasp = ctx.grasp.top_down(cube)
            ctx.gripper.open()
            ctx.arm.move_above(grasp, speed=speed)
            ctx.arm.move_to(grasp, speed=speed / 2)
            ctx.gripper.close()
            if ctx.gripper.is_holding() is not False:  # None means that this arm can't tell
                ctx.arm.put_down(place, speed=speed)
                filled = [*kept, place]
        except Refused as refused:
            ctx.log(f"I try again, because of this: {refused}")
        ctx.arm.home()  # out of the camera's way
    return ctx.check_success()
