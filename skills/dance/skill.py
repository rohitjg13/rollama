from ropaca.sdk import Context, Pose, Result, skill

# Where the hand is on each beat: how far to the left, and how far up. 1 is as far as it goes.
SWAY = ((1, 0), (-1, 0), (1, 0), (-1, 0))
BOB = ((0, 1), (0, -1), (0, 1), (0, -1))
ROUND = ((1, 0), (0, 1), (-1, 0), (0, -1))
CROSS = ((1, 1), (-1, -1), (-1, 1), (1, -1))
CLAP = None
DANCE = (SWAY, ROUND, BOB, CLAP, SWAY, CROSS, BOB, CLAP)


@skill
def dance(ctx: Context, bpm: int, bars: int) -> Result:
    # Every arm has its own size and speed. The steps begin large. If one takes longer than a beat,
    # the next ones are smaller, and in the end there is only one on every second beat, or fourth.
    beat, every = 60 / bpm, 1
    widest, step, clap = 0.2 * ctx.robot.reach, 0.2 * ctx.robot.reach, 0.4
    far = 0.5 * ctx.robot.reach
    ctx.arm.move_to(Pose(position=(far, 0, far)))
    start = ctx.time + beat

    number = done = late = 0
    while number < 4 * bars:
        ctx.wait(max(0, start + number * beat - ctx.time))
        steps = DANCE[done // 4 % len(DANCE)]
        if steps is CLAP:
            ctx.gripper.set(clap)
            ctx.gripper.close()
        else:
            side, up = steps[done % 4]
            ctx.arm.move_to(Pose(position=(far, side * step, far + up * step / 2)), speed=1)
        done += 1
        number += every
        if ctx.time <= start + number * beat:
            continue

        late += 1
        while start + number * beat < ctx.time:
            number += every  # leave this one out, and be right on the next
        if steps is CLAP:
            clap *= 0.7
        elif step > widest / 3:
            step *= 0.7
        else:
            every, step = 2 * every, widest

    ctx.log(f"{done} steps, at the end one every {every} beats. {late} of them took too long.")
    ctx.arm.home()
    return ctx.check_success()
