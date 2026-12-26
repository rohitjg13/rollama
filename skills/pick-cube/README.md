# pick-cube

Finds a coloured cube with the front camera, picks it up from above and lifts it.

    rollama run pick-cube --sim --object "red cube"

| Option | Default | |
|---|---|---|
| `--object` | needed | A colour (red, orange, yellow, green, blue or purple) and a shape (`cube` or `block`) |
| `--speed` | 0.5 | From 0.1 (slow) to 1 (as fast as the arm may go) |

**Needs:** at least 5 joints, a gripper with two fingers that opens 35 mm, and a front camera. The hand
must be able to point down at the table between 17 and 30 cm from the arm's base.

**Tested:** in simulation. Untested on hardware.
