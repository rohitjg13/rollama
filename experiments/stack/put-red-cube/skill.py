from ropaca.sdk import Context, Result, skill

THERE = 0.22, 0.11


@skill
def put_red_cube(ctx: Context, speed: float) -> Result:
    cube = ctx.vision.find("red cube")
    if cube is None:
        return ctx.fail("object_not_found", "I can't see a red cube.")
    grasp = ctx.grasp.top_down(cube)
    ctx.gripper.open()
    ctx.arm.move_above(grasp, speed=speed)
    ctx.arm.move_to(grasp, speed=speed / 2)
    ctx.gripper.close()
    ctx.arm.put_down(THERE, speed=speed)
    return ctx.check_success()
