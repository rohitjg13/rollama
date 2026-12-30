# draw-shape

Draws a shape about 5 to 7 cm wide on paper, in one line, with a pen that the hand holds from the beginning.

    ropaca run draw-shape --sim --shape star

| Option | Default | |
|---|---|---|
| `--shape` | needed | `triangle`, `square`, `pentagon`, `hexagon`, `circle`, `star`, `house` or `heart` |
| `--speed` | 0.3 | From 0.1 (slow) to 1 (as fast as the arm may go). An arm that can't stay on the line goes slower by itself, but not at 1 |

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

We then tested all arms again, also newer ones and with a newer ropaca. [The table of all results](../../README.md#does-it-work) has those numbers.

| Arm | Star, simulated |
|---|---|
| SO-101 | 100 of 100 |
| WidowX 250 S | **0 of 30** |
| ReactorX-200 | 30 of 30 |
| Franka Panda | 30 of 30 |
| Kinova Gen3 lite | 30 of 30 |

**These numbers are older than the rule that an arm slows down where it would leave the line.** With it, in 10 new scenes each:

| Arm | Star | Circle | Triangle |
|---|---|---|---|
| SO-101 | 10 of 10 | 10 of 10 | 10 of 10 |
| ReactorX-200 | 10 of 10 | 10 of 10 | 10 of 10 |
| WidowX 250 S | 10 of 10 | 10 of 10 | 10 of 10 |
| ARX L5 | 10 of 10 | 10 of 10 | 10 of 10 |
| ViperX 300 S | **0 of 10** | **0 of 10** | 10 of 10 |

The simulated WidowX, ViperX and L5 sink under their own weight and follow late. Before, all three failed at the star and the circle in 10 of 10. Now they
take 1.4 to 2.5 times as long. **The ViperX still fails at both**: its pen is 3.1 to 3.4 mm beside the line, and 3 are allowed. With `--speed 0.1`, it
failed at both in 3 of 3 as well. [Why](../../docs/decisions.md). The SO-101 is as fast as before.

The five other shapes worked in 3 of 3 on the WidowX with this rule. Without it, they worked in 3 of 3 on the first five arms.

**A homemade arm with hobby servos can't say where it is.** So ropaca can't notice that its pen is beside the line, and doesn't slow it down.

The table is always empty, so the trials hardly differ from each other. They say that the arm can do it, and little about
how reliable it is.

**Untested on hardware.** Nobody has tried it on a real arm.
