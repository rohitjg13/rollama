from ropaca.sdk import Context, Result, skill


@skill
def press_button(ctx: Context, button: str, speed: float) -> Result:
    # Pressing the wrong one can be worse than pressing none, so any doubt ends it here.
    found = ctx.vision.find_all(button)
    if len(found) != 1:
        why = f"I see {len(found)} of them" if found else "I can't see it"
        return ctx.fail("object_not_found", f"I didn't press the {button}, because {why}.")

    ctx.arm.press(found[0], speed=speed)  # once, and never again, even if it isn't sure
    ctx.arm.home()
    return ctx.check_success()
