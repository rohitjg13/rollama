# draw-shape

Draws a shape about 5 to 7 cm wide on paper, in one line, with a pen that the hand holds from the beginning.

    ropaca run draw-shape --sim --shape star

| Option | Default | |
|---|---|---|
| `--shape` | needed | `triangle`, `square`, `pentagon`, `hexagon`, `circle`, `star`, `house` or `heart` |
| `--speed` | 0.3 | From 0.1 (slow) to 1 (as fast as the arm may go) |

**Needs:** at least 5 joints and a gripper with two fingers. The pen has to stick out 4 cm beyond the fingertips. If it is
longer than that, the arm presses it into the table. The paper lies 19 to 28 cm in front of the arm's base. It needs no camera.

**It worked if** there is a line wherever one should be and nowhere else, at most 3 mm off. ropaca checks that itself.

**Limits:**

- Size and place are fixed, because the check needs to know them beforehand.
- It doesn't look at the paper, and draws beside it if it lies somewhere else.
- A pen that slips in the hand, or that doesn't write, wasn't simulated.

## Tested

In simulation, in new scenes, with ropaca 0.4.5. These were ordinary tests and not ropaca's `--final` ones, because those need a
person who has agreed to the scenes. Their seeds weren't used while the robot skill was written.

We then tested the other arms again, 20 times each. [The table of all results](../../README.md#does-it-work) has those numbers.

| Arm | Star, simulated |
|---|---|
| SO-101 | 100 of 100 |
| WidowX 250 S | **0 of 30** |
| ReactorX-200 | 30 of 30 |
| Franka Panda | 30 of 30 |
| Kinova Gen3 lite | 30 of 30 |

**On the WidowX, the star and the circle fail** at the normal speed: every time, a piece of a line is missing. With `--speed 0.1`, the
star worked in 30 of 30, and the circle still in 0 of 3. The simulated WidowX has soft motors. It sinks under its own weight, and follows about a tenth
of a second late. ropaca only corrects the first, and only while an arm stands still, so the tip of the pen is up to 2.6 mm above the paper on the way.
[Why it doesn't correct more](../../docs/decisions.md).

The six other shapes worked in 3 of 3 on each of these arms, and so did the circle on all but the WidowX.

The table is always empty, so the trials hardly differ from each other. They say that the arm can do it, and little about
how reliable it is.

**Untested on hardware.** Nobody has tried it on a real arm.
