from ropaca.sdk import Context, Pose, Result, skill


@skill
def touch_in_order(ctx: Context) -> Result:
    cubes = {colour: ctx.vision.find(f"{colour} cube") for colour in ("red", "green", "blue")}
    for colour, cube in cubes.items():
        if cube is None:
            return ctx.fail("object_not_found", f"I can't see a {colour} cube.")

    ctx.gripper.close()
    for colour, cube in cubes.items():
        x, y, z = cube.position
        # From above, onto the middle of its top: that keeps the hand clear of the other cubes.
        # 4 mm deeper than the top, so that it really touches.
        top = Pose(position=(x, y, z + cube.size[2] / 2 - 0.004), rotation=ctx.grasp.top_down(cube).pose.rotation)
        if not ctx.arm.can_reach(top):
            ctx.log(f"The arm can't reach the {colour} cube straight down.")
            top = Pose(position=top.position)
        ctx.arm.move_above(top)
        ctx.arm.move_line(top)
        ctx.log(f"TIP {1000*(ctx.arm.pose.position[2] - top.position[2]):.1f} mm above the goal")
        ctx.arm.lift(0.06)
    ctx.arm.home()
    return ctx.check_success()
