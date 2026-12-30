# tic-tac-toe

Plays a game with three cubes for each side. The arm moves both. One side thinks a few moves ahead, and begins. The other plays at
random, so you can guess who wins.

    ropaca run tic-tac-toe --sim
    ropaca run tic-tac-toe --sim --player "green cube" --opponent "purple cube"

| Option | Default | |
|---|---|---|
| `--player` | `red cube` | Whose side thinks. Red, orange, yellow, green, blue or purple |
| `--opponent` | `blue cube` | Whose side plays at random. It needs another colour |
| `--speed` | 0.7 | From 0.1 (slow) to 1 (as fast as the arm may go) |

**The rules:** three in a row win. Once all six cubes are on the board, a move takes one of your own to any free square. So a game
never ends in a draw.

**Needs:** at least 5 joints, a gripper with two fingers that opens 35 mm, and a front camera. The hand must be able to
point down at the table between 17 and 30 cm from the arm's base. The board needs no lines: its squares are 6 cm wide, and the one in
the middle is 23 cm in front of the arm's base. The cubes are 2 to 2.5 cm wide and lie beside it, 12 to 16 cm to each side, at least
3.5 cm apart.

In the end, the robot skill looks at the winner's row once more. If the cube in the middle isn't in line, it puts it right.

**It worked if** the player's three cubes lie in a straight line in the end, at most 12 cm from one to the next, and the arm has let
go. ropaca checks that itself.

**Limits:**

- **You can't play against it.** You would have to reach under the arm while it is switched on, and
  [nobody should do that](https://github.com/rohitjg13/ropaca/blob/main/SAFETY.md).
- ropaca checks the end of the game, and not whether both sides kept to the rules. `ropaca logs` shows every move.
- If the camera can't tell two cubes of one colour apart, because one of them hides too much of the other, it says how many it sees,
  and doesn't begin.

## Tested

In simulation, in new scenes, with ropaca 0.4.5 and the camera. These were ordinary tests and not ropaca's `--final` ones, because those need a
person who has agreed to the scenes. Their seeds weren't used while the robot skill was written.

We then tested all arms again, also newer ones and with a newer ropaca. [The table of all results](../../README.md#does-it-work) has those numbers.

| Arm | The player won, simulated |
|---|---|
| SO-101 | 89 of 100 |
| WidowX 250 S | 27 of 30 |
| ReactorX-200 | 24 of 30 |
| Franka Panda | 21 of 30 |
| Kinova Gen3 lite | 24 of 30 |

In 27 of the 35 failures, two cubes looked like one from the beginning, and the arm moved nothing. In 5, the three cubes weren't
in a straight line in the end. In 3, all with the Panda, the arm couldn't get at a cube.

Since then, ropaca can tell such cubes apart. In 140 more new scenes, once with the old camera code and once with the new one, the
player won 116 times before and 130 times after: 32 and 38 of 40 on the SO-101, 36 and 40 of 40 on the WidowX, 32 and 33 of 40 on the Gen3 lite,
and 16 and 19 of 20 on the Panda. In all 10 games that were still lost, the three cubes weren't in a straight line in the end.

We played these again to see why. In 7 of the 10, the open hand had pushed a cube out of its place while it worked beside it. In the 3 others,
the arm had put the cubes down a little beside their squares, because the camera is never quite exact. Now the hand opens only a little on a full
board, and the robot skill looks at the winner's row in the end and straightens it. In 120 new scenes, once with the old code and once with the
new one, the player won 112 times before and 119 times after: 36 and 40 of 40 on the Gen3 lite, 38 and 40 of 40 on the SO-101, 18 and 19
of 20 on the Panda, and 20 of 20 both times on the WidowX. In the game that was still lost, on the Panda, the camera was 14 mm off.

**Untested on hardware.** Nobody has tried it on a real arm.
