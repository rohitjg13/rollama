# sort-by-colour

Puts all cubes of one colour into an area on the left of the arm, and those of another into one on the right. It looks again
after every cube, and leaves alone what already lies in the right place.

    ropaca run sort-by-colour --sim
    ropaca run sort-by-colour --sim --left "yellow cube" --right "green cube"

| Option | Default | |
|---|---|---|
| `--left` | `red cube` | What goes to the left. Red, orange, yellow, green, blue or purple |
| `--right` | `blue cube` | What goes to the right. It needs another colour |
| `--speed` | 0.5 | From 0.1 (slow) to 1 (as fast as the arm may go) |

**Needs:** at least 5 joints, a gripper with two fingers that opens 35 mm, and a front camera. The hand must be able to
point down at the table between 17 and 30 cm from the arm's base. The cubes are 2 to 3 cm wide and at least 4 cm apart.

**It worked if** every cube of both colours lies completely in its area, and the arm has let go of it. Both areas are 16 to
28 cm in front of the middle of the arm's base, and 6 to 16 cm to its side. ropaca checks that itself. It is fine if one of the
colours isn't there at all.

**Limits:**

- It was tested with up to two cubes of each colour. An area has room for about four.
- A cube of a third colour may be moved to the middle if it is in the way. ropaca doesn't check what happens to it.
- Two cubes of the same colour that touch look like one strange thing, and so do two of which one hides much of the other. It
  leaves them where they are.

## Tested

In simulation, in new scenes, with ropaca 0.4.5 and the camera. These were ordinary tests and not ropaca's `--final` ones, because those need a
person who has agreed to the scenes. Their seeds weren't used while the robot skill was written.

We then tested all arms again, also newer ones and with a newer ropaca. [The table of all results](../../README.md#does-it-work) has those numbers.

| Arm | Worked, simulated |
|---|---|
| SO-101 | 97 of 100 |
| WidowX 250 S | 30 of 30 |
| ReactorX-200 | 30 of 30 |
| Franka Panda | 28 of 30 |
| Kinova Gen3 lite | 28 of 30 |

In 5 of the 7 failures it moved the same cubes to and fro until it had used up its moves or its 5 minutes. In one, a cube was hidden
behind others. In one, the arm couldn't get at a cube.

**Untested on hardware.** Nobody has tried it on a real arm.
