from ropaca.sdk import Context, Refused, Result, skill

TRIES = 3


@skill
def stack_cubes(ctx: Context, top: str, bottom: str, speed: float) -> Result:
    if top == bottom:
        return ctx.fail("object_not_found", f"I can't tell one {top} from another.")

    lower, on_top = None, False
    for _ in range(TRIES):
        upper, seen = ctx.vision.find(top), ctx.vision.find(bottom)
        if on_top and upper and lower and seen is None:
            # The upper one hides the lower one from the camera. If it stands on it, it seems to be
            # closer to the arm. If it fell down in front of it, it is farther away.
            if upper.position[0] < lower.position[0] + 0.015:
                break
            ctx.log(f"The {top} fell down in front of the {bottom}.")
        lower = seen or lower
        if upper is None or lower is None:
            missing = top if upper is None else bottom
            return ctx.fail("object_not_found", f"I can't see a {missing}.")

        try:
            grasp = ctx.grasp.top_down(upper)
            ctx.gripper.open()
            ctx.arm.move_above(grasp, speed=speed)
            ctx.arm.move_to(grasp, speed=speed / 2)
            ctx.gripper.close()
            if ctx.gripper.is_holding() is not False:  # None means that this arm can't tell
                ctx.arm.put_down(lower, speed=speed)
                on_top = True
        except Refused as refused:
            ctx.log(f"I try again, because of this: {refused}")
        ctx.arm.home()  # out of the camera's way
    return ctx.check_success()
