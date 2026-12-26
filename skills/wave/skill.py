from rollama.sdk import Context, Pose, Result, skill


@skill
def wave(ctx: Context, times: int, speed: float) -> Result:
    # Every arm has its own size, so the places depend on how far this one can reach.
    far = 0.5 * ctx.robot.reach
    side = 0.25 * ctx.robot.reach

    for _ in range(times):
        for y in (side, -side):
            ctx.arm.move_to(Pose(position=(far, y, far)), speed=speed)
    ctx.arm.home(speed=speed)
    return ctx.check_success()
