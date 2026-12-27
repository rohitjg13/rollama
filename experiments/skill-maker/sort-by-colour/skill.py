import math

from ropaca.sdk import Context, Pose, Refused, Result, skill

QUARTERS = (0, math.pi / 2, -math.pi / 2, math.pi)
SIDES = {"red": 1, "blue": -1}  # left is where y is above 0
FAR = 0.16  # a held cube slips a little with every centimetre, so a longer way is done in two


# --- hand helpers, the same in each skill
def closing(rotation):
    """The direction on the table in which the fingers close: the hand's own +y."""
    w, x, y, z = rotation
    return 2 * (x * y - w * z), 1 - 2 * (x * x + z * z)


def turned(pose, around, angle):
    """The same pose, turned about the vertical line through `around`."""
    c, s = math.cos(angle), math.sin(angle)
    dx, dy = pose.position[0] - around[0], pose.position[1] - around[1]
    w, x, y, z = pose.rotation
    a, b = math.cos(angle / 2), math.sin(angle / 2)
    return Pose(
        position=(around[0] + c * dx - s * dy, around[1] + s * dx + c * dy, pose.position[2]),
        rotation=(a * w - b * z, a * x - b * y, a * y + b * x, a * z + b * w),
    )


def room(ctx, pose, around, others):
    """How far the open hand stays away from the nearest other cube, 5 cm being plenty."""
    fx, fy = closing(pose.rotation)
    side = (around[0] - pose.position[0]) * fx + (around[1] - pose.position[1]) * fy
    wide = ctx.robot.max_opening + 0.02
    # A hand that isn't centred on the cube has one finger that stays and one that swings out.
    low, high = (-wide / 2, wide / 2) if abs(side) < 0.005 else (-0.025, wide) if side > 0 else (-wide, 0.025)
    nearest = 0.05
    for x, y in others:
        dx, dy = x - pose.position[0], y - pose.position[1]
        along = min(high, max(low, dx * fx + dy * fy))
        nearest = min(nearest, math.hypot(dx - along * fx, dy - along * fy))
    return nearest


class Dropped(Exception):
    """The cube fell out of the hand on the way."""


def go(ctx, pose, around, others, angles, carrying=False):
    """Go down to a pose, turned the way that has the most room. Returns the pose, or None."""
    poses = [p for p in (turned(pose, around, a) for a in angles) if ctx.arm.can_reach(p)]
    # The sort is stable, so the first angle wins a tie.
    for p in sorted(poses, key=lambda p: -round(room(ctx, p, around, others), 3)):
        try:
            ctx.arm.move_above(p)
            if carrying and ctx.gripper.is_holding() is False:
                raise Dropped("The cube fell out of the hand on the way.")
            ctx.arm.move_line(p)
            return p
        except Refused as why:
            # can_reach says yes to some poses that the arm then won't go to.
            ctx.log(f"Refused: {why}")
    return None


def pick(ctx, cube, others):
    """Pick up a cube. Returns the grasp and where the cube then sits along the fingers, or None."""
    x, y = cube.position[:2]
    ctx.gripper.open()
    grasp = go(ctx, ctx.grasp.top_down(cube).pose, (x, y), others, QUARTERS)
    if grasp is None:
        return None
    ctx.gripper.close()
    ctx.arm.lift(0.06)
    if ctx.gripper.is_holding() is False:
        return None
    fx, fy = closing(grasp.rotation)
    side = (x - grasp.position[0]) * fx + (y - grasp.position[1]) * fy
    # Closing pulls the cube against the finger that stays, if there is one.
    return grasp, math.copysign(min(abs(side), cube.size[0] / 2), side)


def put(ctx, grasp, held, spot, height, others, angles):
    """Put the cube in the hand on `spot`, `height` above the table. Returns the closing direction."""
    fx, fy = closing(grasp.rotation)
    pose = Pose(
        position=(spot[0] - held * fx, spot[1] - held * fy, grasp.position[2] + height + 0.002),
        rotation=grasp.rotation,
    )
    pose = go(ctx, pose, spot, others, angles, carrying=True)
    if pose is None:
        return None
    let_go(ctx)
    return closing(pose.rotation)


def let_go(ctx):
    """Open the hand and go up. Where an open finger would touch the table, open a little higher."""
    for _ in range(4):
        try:
            ctx.gripper.open()
            break
        except Refused as why:
            ctx.log(f"Refused: {why}")
            ctx.arm.lift(0.01)
    ctx.arm.lift(0.06)


# --- end


def spots(ctx, cube, side, others):
    """Free places to put a cube, the best one first: on its own side, or at least nearer to it."""
    down = ctx.grasp.top_down(cube).pose
    x0, y0 = cube.position[:2]
    # The part of the table that skill.yaml asks for: 17 to 30 cm away, at most 45 degrees to a side.
    grid = [(0.02 * i, 0.02 * j) for i in range(5, 16) for j in range(-10, 11)]
    grid = [(x, y) for x, y in grid if 0.17 <= math.hypot(x, y) <= 0.30 and abs(y) <= x]

    def left(y):
        return max(0, 0.06 - side * y)

    def gap(spot):
        return min((math.dist(spot, o) for o in others), default=1)

    def rank(spot):
        return -min(gap(spot), 0.075), left(spot[1]), math.dist(spot, (x0, y0))

    # Two cubes of one colour that touch aren't recognised any more, so there has to be room between them.
    near = [s for s in grid if math.dist(s, (x0, y0)) <= FAR and left(s[1]) < max(0.001, left(y0) - 0.03)]
    near = [s for s in near if gap(s) >= 0.07]
    rest = [s for s in grid if s not in near and left(s[1]) == 0]
    for spot in sorted(near, key=rank) + sorted(rest, key=rank):
        if ctx.arm.can_reach(Pose(position=(*spot, down.position[2]), rotation=down.rotation)):
            yield spot


def look(ctx, count):
    """All the cubes. If some are missing, the arm may be in the way, so it moves aside."""
    most = []
    for aside in (None, (0.15, 0.15, 0.15), (0.15, -0.15, 0.15)):
        try:
            if aside:
                ctx.arm.move_to(Pose(position=aside))
        except Refused as why:
            ctx.log(f"Refused: {why}")
            continue
        most = max(most, [(colour, c) for colour in SIDES for c in ctx.vision.find_all(f"{colour} cube")], key=len)
        if len(most) >= count:
            break
    ctx.log(f"SEEN of {count}: " + ", ".join(f"{k} {c.position[0]:.3f} {c.position[1]:.3f}" for k, c in most))
    return most


@skill
def sort_by_colour(ctx: Context) -> Result:
    known = []  # the last time that all cubes were seen
    for attempt in range(20):
        cubes = look(ctx, len(known))
        if not cubes and not known:
            return ctx.fail("object_not_found", "I can't see any red or blue cubes.")
        # A corner reaches 0.7 of a cube's width out from its middle. The rest is for the camera's error.
        wrong = [(k, c) for k, c in cubes if c.position[1] * SIDES[k] < 0.7 * c.size[0] + 0.01]
        if len(cubes) >= len(known):
            known = cubes
            if not wrong:
                return ctx.check_success()
        elif not wrong:
            # Cubes that touch or cover each other aren't seen. So take away one that was there before.
            seen = {k: [c.position[:2] for q, c in cubes if q == k] for k in SIDES}
            wrong = [(k, c) for k, c in known if all(math.dist(c.position[:2], p) > 0.03 for p in seen[k])] or cubes
        colour, cube = wrong[attempt % len(wrong)]
        others = [c.position[:2] for _, c in cubes if c is not cube]
        try:
            held = pick(ctx, cube, others)
            if held:
                for spot in spots(ctx, cube, SIDES[colour], others):
                    if put(ctx, *held, spot, 0, others, QUARTERS):
                        ctx.log(f"PUT {spot[0]:.3f} {spot[1]:.3f}")
                        break
        except (Refused, Dropped) as why:
            ctx.log(f"Stopped: {why}")
            let_go(ctx)
        ctx.arm.home()
    return ctx.fail("dropped", "Some cubes are still on the wrong side.")
