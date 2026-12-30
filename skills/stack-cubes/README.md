# stack-cubes

Picks up one cube, puts it on top of another and looks again. If it fell down, it tries again, three times in all.

    ropaca run stack-cubes --sim
    ropaca run stack-cubes --sim --top "green cube" --bottom "yellow cube"

| Option | Default | |
|---|---|---|
| `--top` | `red cube` | The cube that goes on top. Red, orange, yellow, green, blue or purple |
| `--bottom` | `blue cube` | The cube that stays where it is. It needs another colour |
| `--speed` | 0.5 | From 0.1 (slow) to 1 (as fast as the arm may go) |

**Needs:** at least 5 joints, a gripper with two fingers that opens 35 mm, and a front camera. The hand must be able to
point down at the table between 17 and 30 cm from the arm's base. The cubes are 2 to 3 cm wide and at least 4 cm apart.

**It worked if** the upper cube stands on the lower one and the arm has let go. ropaca checks that itself, and in simulation it
knows where the cubes really are.

**Limits:** the camera can't see how high a cube is. Once the upper cube hides the lower one, the robot skill guesses from where
it seems to be whether it stands on it.

## Tested

In simulation, in new scenes, with ropaca 0.4.5 and the camera. These were ordinary tests and not ropaca's `--final` ones, because those need a
person who has agreed to the scenes. Their seeds weren't used while the robot skill was written.

We then tested all arms again, also newer ones and with a newer ropaca. [The table of all results](../../README.md#does-it-work) has those numbers.

| Arm | Worked, simulated |
|---|---|
| SO-101 | 96 of 100 |
| WidowX 250 S | 30 of 30 |
| ReactorX-200 | 29 of 30 |
| Franka Panda | 27 of 30 |
| Kinova Gen3 lite | 30 of 30 |

In 4 of the 8 failures, the upper cube had fallen down behind the lower one, where the camera can't see it. In 2 it stood too far to one side,
and in 2 the robot skill tried three times in vain.

**Untested on hardware.** Nobody has tried it on a real arm.
