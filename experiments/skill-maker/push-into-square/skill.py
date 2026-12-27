import math

from ropaca.sdk import Context, Pose, Refused, Result, skill

QUARTERS = (0, math.pi / 2, -math.pi / 2, math.pi)
MIDDLE, HALF = (0.20, 0.10), 0.05  # the marked square, which the camera can't see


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


def find(ctx, what):
    """Find a cube. If it isn't seen, the arm may be in the way, so it moves aside."""
    cube = ctx.vision.find(what)
    for aside in ((0.15, 0.15, 0.15), (0.15, -0.15, 0.15)):
        if cube is not None:
            break
        try:
            ctx.arm.move_to(Pose(position=aside))
            cube = ctx.vision.find(what)
        except Refused as why:
            ctx.log(f"Refused: {why}")
    return cube


def inside(cube, spare):
    """Is the whole cube in the square, with this much to spare?"""
    corner = cube.size[0] / 2 * (abs(math.cos(cube.turn)) + abs(math.sin(cube.turn)))
    return max(abs(cube.position[0] - MIDDLE[0]), abs(cube.position[1] - MIDDLE[1])) + corner + spare < HALF


@skill
def push_into_square(ctx: Context) -> Result:
    # The cube is carried, not pushed: only where it ends counts, and a held cube can't roll away.
    for attempt in range(5):
        cube = find(ctx, "red cube")
        ctx.log(f"SEEN {cube!r}")
        if cube is None:
            return ctx.fail("object_not_found", "I can't see a red cube.")
        if inside(cube, 0.01):
            return ctx.check_success()
        try:
            held = pick(ctx, cube, [])
            if held:
                put(ctx, *held, MIDDLE, 0, [], QUARTERS)
        except (Refused, Dropped) as why:
            ctx.log(f"Stopped: {why}")
            let_go(ctx)
        ctx.arm.home()
    return ctx.fail("dropped", "The red cube doesn't stay in the square.")
