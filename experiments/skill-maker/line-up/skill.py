import math

from ropaca.sdk import Context, Pose, Refused, Result, skill

QUARTERS = (0, math.pi / 2, -math.pi / 2, math.pi)
COLOURS = ("red", "green", "blue")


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


def in_a_row(points, off):
    """Is the middle one at most `off` from the line through the other two, with neighbours close?"""
    a, m, b = min(
        ((points[i], points[j], points[k]) for i, j, k in ((0, 1, 2), (1, 0, 2), (0, 2, 1))),
        key=lambda p: math.dist(p[0], p[1]) + math.dist(p[1], p[2]),
    )
    across = (b[0] - a[0]) * (m[1] - a[1]) - (b[1] - a[1]) * (m[0] - a[0])
    return abs(across) / math.dist(a, b) <= off and max(math.dist(a, m), math.dist(m, b)) <= 0.115


def on_table(spot):
    # The part of the table that skill.yaml asks for: 17 to 30 cm away, at most 45 degrees to a side.
    return 0.175 <= math.hypot(*spot) <= 0.29 and abs(spot[1]) <= 0.95 * spot[0]


def one_move(points):
    """Every way to make a row by moving one cube: (length of the way, which cube, spot, row's direction)."""
    for i in range(3):
        a, b = (points[j] for j in range(3) if j != i)
        gap = math.dist(a, b)
        row = (b[0] - a[0]) / gap, (b[1] - a[1]) / gap
        spots = []
        if 0.11 <= gap <= 0.22:
            spots.append(((a[0] + b[0]) / 2, (a[1] + b[1]) / 2))
        if 0.055 <= gap <= 0.11:
            for s in (0.07, 0.09):
                spots += [(a[0] - s * row[0], a[1] - s * row[1]), (b[0] + s * row[0], b[1] + s * row[1])]
        for spot in filter(on_table, spots):
            yield math.dist(points[i], spot), i, spot, row


def moves(points):
    """The next move, the best one first."""
    found = sorted(one_move(points))
    if found:
        return found
    # The cubes are too far apart, or too close. So bring one next to another, such that one more move does it.
    for i in range(3):
        for j in range(3):
            for k in range(16 if i != j else 0):
                row = math.cos(k * math.pi / 8), math.sin(k * math.pi / 8)
                spot = points[j][0] + 0.09 * row[0], points[j][1] + 0.09 * row[1]
                after = [spot if n == i else p for n, p in enumerate(points)]
                if on_table(spot) and math.dist(spot, points[3 - i - j]) > 0.06:
                    then = min(one_move(after), default=None)
                    if then:
                        found.append((math.dist(points[i], spot) + then[0], i, spot, row))
    return sorted(found)


@skill
def line_up(ctx: Context) -> Result:
    error = (0.0, 0.0)  # how far from its spot a cube lands, seen by the camera
    for attempt in range(9):
        cubes = [find(ctx, f"{colour} cube") for colour in COLOURS]
        if None in cubes:
            return ctx.fail("object_not_found", f"I can't see a {COLOURS[cubes.index(None)]} cube.")
        points = [c.position[:2] for c in cubes]
        ctx.log("SEEN " + ", ".join("%.3f %.3f" % p for p in points))
        if attempt and way:
            dx, dy = points[i][0] - spot[0], points[i][1] - spot[1]
            miss = dx * way[0] + dy * way[1]
            ctx.log(f"MISS along {1000*miss:.1f} across {1000*(dx * way[1] - dy * way[0]):.1f}")
            if abs(miss) < 0.02:  # more than that means that the cube fell over or was knocked away
                error = error[0] + miss * way[0], error[1] + miss * way[1]
        if in_a_row(points, 0.004 if attempt < 5 else 0.007):
            return ctx.check_success()
        way = held = None
        plans = moves(points)
        try:
            for i in dict.fromkeys(plan[1] for plan in plans):
                others = [p for n, p in enumerate(points) if n != i]
                held = pick(ctx, cubes[i], others)
                if held:
                    break
            for _, cube, spot, row in plans if held else ():
                if cube != i:
                    continue
                # The fingers close across the row, so they stay clear of the neighbours, and the
                # cube slips along the row rather than out of it.
                fx, fy = closing(held[0].rotation)
                turn = math.remainder(math.atan2(row[0], -row[1]) - math.atan2(fy, fx), math.pi)
                nx, ny = -row[1], row[0]
                miss = error[0] * nx + error[1] * ny
                aim = spot[0] - miss * nx, spot[1] - miss * ny
                way = put(ctx, *held, aim, 0, others, (turn, turn - math.copysign(math.pi, turn)))
                if way:
                    break
            if held and not way:
                put(ctx, *held, points[i], 0, others, QUARTERS)  # back to where it was
        except (Refused, Dropped) as why:
            ctx.log(f"Stopped: {why}")
            let_go(ctx)
        ctx.arm.home()
    return ctx.fail("dropped", "The cubes don't stay in a row.")
