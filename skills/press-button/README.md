# press-button

Presses the button of the colour that you name, once, from above. If it can't see that button, or sees two of them, it presses
nothing and says why.

    ropaca run press-button --sim --button "red button"

| Option | Default | |
|---|---|---|
| `--button` | needed | `"red button"`, or orange, yellow, green, blue or purple |
| `--speed` | 0.5 | From 0.1 (slow) to 1 (as fast as the arm may go) |

**Needs:** at least 5 joints and a front camera. The hand must be able to point down at the table between 17 and 30 cm from the
arm's base. The buttons are round, 3 to 4 cm wide and half as high, stand on the table, and are at least 4 cm apart.

**It worked if** the arm pressed exactly this button, exactly once, and no other. ropaca checks that itself.

**Limits:** how hard a real button is to press wasn't simulated. Don't use it where a wrong or a missed press could hurt someone or
break something.

## Tested

In simulation, in new scenes, with ropaca 0.4.5 and the camera. These were ordinary tests and not ropaca's `--final` ones, because those need a
person who has agreed to the scenes. Their seeds weren't used while the robot skill was written.

We then tested the other arms again, 40 times each. [The table of all results](../../README.md#does-it-work) has those numbers.

| Arm | Worked, simulated |
|---|---|
| SO-101 | 100 of 100 |
| WidowX 250 S | 30 of 30 |
| ReactorX-200 | 30 of 30 |
| Franka Panda | 33 of 33, and 9 that never began, because the computer was too busy |
| Kinova Gen3 lite | 30 of 30 |

All of that is with the red button. It never pressed a wrong one.

**Untested on hardware.** Nobody has tried it on a real arm.
