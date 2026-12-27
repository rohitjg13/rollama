"""What the robot does. Change something, save the file, and run the skill again."""

from ropaca.sdk import Context, Pose, Result, skill


@skill
def hello(ctx: Context) -> Result:
    # Arms differ in size, so these places depend on how far this one can reach.
    reach = ctx.robot.reach

    # A place is in metres from the middle of the arm's base: forward, to its left, and up.
    for height in (0.55, 0.4, 0.55, 0.4):
        ctx.arm.move_to(Pose(position=(0.5 * reach, 0, height * reach)))
    ctx.arm.home()

    # Ask this at the end. What has to be true then is in skill.yaml, under `success`.
    return ctx.check_success()
