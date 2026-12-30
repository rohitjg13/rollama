# Conventions

For contributors. You don't need this page to use ropaca.

Most robot bugs are unit bugs and frame bugs. These choices are made once, here, and each gets its
tests along with the code that uses it.

## Units

| Quantity | Inside the code | In YAML files |
|---|---|---|
| Length | metres | `_mm` |
| Angle | radians | `_deg` |
| Time | seconds | `_s` |
| Mass | kilograms | `_g` |
| Force | newtons | not used yet |
| Joint speed | radians per second | `_dps`, degrees per second |
| Tool speed | metres per second | `_mps` |

Convert at the edge, when a file is read or a message to a motor is written, and nowhere else. A YAML
field that has a unit says so in its name. A bare `reach: 300` is a mistake.

## Frames

All frames are right-handed.

**Base frame.** The origin is on the table, directly under the arm's first axis. +x points forward,
+y left and +z up. Positions of objects, the workspace and targets are in this frame.

**Tool frame.** The origin is midway between the closed fingertips. +z points out of the gripper, along
the direction it approaches. +y is the line along which the fingers close. An arm reaching straight
down has its tool +z pointing along base -z.

**Camera frame.** The one OpenCV uses: +z into the scene, +x right, +y down.

Model files have frames of their own, and they rarely match these. A profile corrects them with two
fixed transforms, `base_offset` and `tool_offset`, so that nothing after the profile has to know.

## Gripper

A number from 0.0 to 1.0. **0.0 is closed and 1.0 is open.** It means the same thing on every arm,
whatever the motor does.

## Rotations

- Quaternions inside the code, in **w, x, y, z** order, unit length.
- Rotation vectors in actions: the axis, scaled by the angle in radians.
- Roll, pitch, yaw only in YAML, as `rpy_deg`. They are applied about the fixed x, then y, then z axis,
  as in URDF.

## Actions

A joint action states its space and mode. An `ee` action also states its frame and rotation. None of
these has a default, because guessing wrong moves an arm.

| | Choices | Meaning |
|---|---|---|
| Space | `joint`, `ee` | Joint angles, or the pose of the tool |
| Mode | `absolute` | The target itself |
| | `relative` | An offset from the state **when the prediction was made** |
| | `delta` | An offset from the **previous action** |
| Frame | `base`, `tool` | Which frame an `ee` action is written in |
| Rotation | `rotvec` | A rotation vector |
| | `quarter_turn` | Only the turn about the vertical, as the cosine and sine of four times the angle. So a quarter turn changes nothing |

The difference between `relative` and `delta` matters when a policy predicts several actions at once.
With `relative`, every action in the chunk is measured from the same starting state. With `delta`, each
one builds on the one before.

These are LeRobot's meanings. Watch out when reading other code: OpenPI says "delta" for what is called
`relative` here, and a gamepad's `delta_x` in LeRobot is a movement of the gripper, not either of these.

Joint angles start at the zero point of the arm's profile. LeRobot's own calibration puts 0 in the middle of each
joint's range. So a policy that was trained with LeRobot's own driver for an arm would move that arm to wrong
places in ropaca, although all names and units match. Only use policies whose examples came from ropaca.

## Images

RGB, 8 bits a channel, height x width x channel. Every image carries the time it was captured, from a
clock that never jumps (`time.monotonic`, or simulated time in a simulation). OpenCV's own functions
expect BGR, so convert at the call.
