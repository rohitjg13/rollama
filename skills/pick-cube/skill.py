from rollama.sdk import Context, Result, skill


@skill
def pick_cube(ctx: Context, object: str, speed: float) -> Result:
    target = ctx.vision.find(object)
    if target is None:
        return ctx.fail("object_not_found", f"I can't see a {object}.")

    grasp = ctx.grasp.top_down(target)
    if not ctx.arm.can_reach(grasp):
        return ctx.fail("out_of_reach", f"The {object} is somewhere this arm can't pick it up.")

    ctx.gripper.open()
    ctx.arm.move_above(grasp, speed=speed)
    ctx.arm.move_to(grasp, speed=speed / 2)
    ctx.gripper.close()
    ctx.arm.lift(0.06, speed=speed)
    return ctx.check_success()
