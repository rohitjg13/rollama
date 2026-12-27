import math

from ropaca.sdk import Context, Pose, Refused, Result, skill

QUARTERS = (0, math.pi / 2, -math.pi / 2, math.pi)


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


def beside(ctx, red, blue):
    """Places on the table next to the blue cube, the one nearest to the red cube first."""
    x, y = blue
    ring = [(x + 0.085 * math.cos(k * math.pi / 8), y + 0.085 * math.sin(k * math.pi / 8)) for k in range(16)]
    down = ctx.grasp.top_down(red).pose
    ring = [s for s in ring if ctx.arm.can_reach(Pose(position=(*s, down.position[2]), rotation=down.rotation))]
    return sorted(ring, key=lambda s: math.dist(s, red.position[:2]))


@skill
def stack_red_on_blue(ctx: Context) -> Result:
    red, blue = ctx.vision.find("red cube"), ctx.vision.find("blue cube")
    if red is None or blue is None:
        return ctx.fail("object_not_found", "I can't see both cubes.")
    size, base = red.size[0], blue.position[:2]
    error = None  # how far off the cube lands, along the closing direction
    ctx.log(f"BEFORE {red!r} {blue!r}")
    for attempt in range(6):
        try:
            # The first trip ends next to the blue cube. It shows how far off the cube lands,
            # and it leaves only a short way for the second one, so that the cube slips less.
            stage = error is None or blue is None
            way = None
            held = pick(ctx, red, [base])
            if held:
                fx, fy = closing(held[0].rotation)
                if stage:
                    for spot in beside(ctx, red, base):
                        way = put(ctx, *held, spot, 0, [base], QUARTERS)
                        if way:
                            break
                else:
                    miss = error[0] * fx + error[1] * fy
                    spot = base[0] - miss * fx, base[1] - miss * fy
                    way = put(ctx, *held, spot, blue.size[2], [], QUARTERS)
        except (Refused, Dropped) as why:
            ctx.log(f"Stopped: {why}")
            let_go(ctx)
            held = None
        ctx.arm.home()
        red, blue = find(ctx, "red cube"), ctx.vision.find("blue cube")
        ctx.log(f"{'STAGED' if stage else 'AFTER'} {red!r} {blue!r}")
        if red is None:
            return ctx.fail("object_not_found", "I can't see the red cube any more.")
        if blue is not None:
            base = blue.position[:2]
        elif red.size[0] > 1.02 * size:
            # The blue cube is hidden and the red one looks bigger, so it is nearer to the camera.
            return ctx.check_success()
        if held and way and stage:
            dx, dy = red.position[0] - spot[0], red.position[1] - spot[1]
            miss = dx * way[0] + dy * way[1]
            ctx.log(f"MISS along {1000*miss:.1f} across {1000*(dx * way[1] - dy * way[0]):.1f}")
            error = miss * way[0], miss * way[1]
    return ctx.fail("dropped", "The red cube doesn't stay on the blue one.")
