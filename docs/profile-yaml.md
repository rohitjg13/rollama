# The fields of profile.yaml

`profile.yaml` describes one type of arm. `ropaca setup` writes it for a homemade arm and for one in ROS, so [you may not need this page](add-your-arm.md). `ropaca profile validate ./my-arm` says what is wrong in a file of yours, and how to correct it. [Conventions](conventions.md) explains the frames, x, y and z.

Fields in **bold** have to be there, and you can leave out the others. The end of a name is its unit: `_mm` is millimetres, `_deg` degrees, `_g` grams, and `_s` seconds.

This one, for example, belongs to an arm that only exists in our tests:

```yaml
schema_version: 1
model: sketch
profile_version: 1.0.0
display_name: "Sketch test arm"
author: ropaca
license: Apache-2.0
controller: {backend: sim}
geometry:
  file: arm.xml
  tool_link: hand
  base_offset: {xyz_mm: [-30, 0, -10], rpy_deg: [0, 0, -90]}
  tool_offset: {xyz_mm: [0, 70, 0], rpy_deg: [-90, -90, 0]}
joints:
  - {name: waist, limits_deg: [-150, 150], max_speed_dps: 120}
  - {name: shoulder, limits_deg: [-60, 100], max_speed_dps: 120}
  - {name: elbow, limits_deg: [-90, 100], max_speed_dps: 120}
  - {name: wrist, limits_deg: [-100, 120], home_deg: 90, max_speed_dps: 120}
  - {name: roll, limits_deg: [-170, 170], max_speed_dps: 180}
gripper:
  type: parallel
  joint: left_finger
  open_mm: 30
  closed_mm: 0
  max_opening_mm: 60
cameras:
  - {role: front, mount: fixed}
limits:
  payload_g: 100
  payload_source: estimated
  max_tool_speed_mps: 0.4
  workspace_mm: {min: [40, -300, 0], max: [330, 300, 400]}
stop_mode: hold
```

## At the top

| Field | What it says | Allowed | Example |
|---|---|---|---|
| **`schema_version`** | Of this format. So far there is only 1. | `1` | `1` |
| **`model`** | What commands call it. Lower-case letters, digits and single hyphens. | text | `my-arm` |
| **`profile_version`** | Three numbers, such as 1.0.0. Results of tests only count for profiles with the same first number. | text | `1.0.0` |
| **`display_name`** | What people see. | text | `My printed arm` |
| **`author`** | Who described the arm. | text | `priya` |
| **`license`** | An SPDX licence name. It says what others may do with this folder. | text | `CC0-1.0` |
| **`controller`** | What moves the arm. | It has [these fields](#controller) |  |
| **`geometry`** | Its shape. | It has [these fields](#geometry) |  |
| **`joints`** | In order, from the base to the gripper. | A list. Each has [these fields](#joints) |  |
| **`gripper`** | Its hand. | It has [these fields](#gripper) |  |
| `cameras` | The cameras that belong to it. | A list. Each has [these fields](#cameras) |  |
| **`limits`** | What it may do as a whole. | It has [these fields](#limits) |  |
| **`stop_mode`** | After a stop, `hold` the position or `release` the motors. | `hold`, `release` | `hold` |
| `power` | Which power supply it needs. ropaca doesn't show this yet. | text | `5 V, 4 A or more` |

## `controller`

| Field | What it says | Allowed | Example |
|---|---|---|---|
| **`backend`** | `sim`: only exists in simulation. `serial_bus`: smart servos. `firmware`: hobby servos on a board with our firmware. `ros2`: an arm that runs in ROS 2. | `sim`, `serial_bus`, `firmware`, `ros2` | `sim` |
| `board` | For `firmware`. So far there is only this one. | `esp32` | `esp32` |
| `arm_controller` | For `ros2`: what moves the joints. | text | `arm_controller` |
| `gripper_controller` | For `ros2`: what moves the gripper. | text | `gripper_controller` |

## `geometry`

The arm's shape, from a URDF or MJCF file.

| Field | What it says | Allowed | Example |
|---|---|---|---|
| **`file`** | The model, in the profile's folder. | text | `my_arm.urdf` |
| **`tool_link`** | The link, body or site at the gripper's tip. | text | `gripper_tip` |
| `base_offset` | From the base frame, on the table, to the origin of the model. | It has [these fields](#base_offset-and-tool_offset) |  |
| `tool_offset` | From `tool_link` to the tool frame, between the fingertips. | It has [these fields](#base_offset-and-tool_offset) |  |

### `base_offset` and `tool_offset`

In `geometry`. A fixed move and turn. The turn is roll, pitch, yaw about the fixed x, y and z axes.

| Field | What it says | Allowed | Example |
|---|---|---|---|
| `xyz_mm` | How far to move, along x, y and z. `[0, 0, 0]` if left out. | three numbers | `[-30, 0, -10]` |
| `rpy_deg` | Roll, pitch and yaw, in this order. `[0, 0, 0]` if left out. | three numbers | `[0, 0, -90]` |

## `joints`

| Field | What it says | Allowed | Example |
|---|---|---|---|
| **`name`** | The joint's name in the geometry file. | text | `base` |
| `actuator` | Its servo, if the backend is `serial_bus` or `firmware`. | It has [these fields](#actuator) |  |
| **`limits_deg`** | From and to where it may turn. | two numbers | `[-90, 90]` |
| `home_deg` | Where it rests. Every run begins there. `0` if left out. | a number | `0` |
| `reversed` | True if the servo turns the opposite way to the model. `false` if left out. | `true` or `false` | `false` |
| **`max_speed_dps`** | How many degrees it may turn in a second. | a number above 0, up to 720 | `60` |
| `max_accel_dps2` | How much faster it may get within a second. If you leave this out, it takes a quarter of a second to its full speed. | a number above 0 | `240` |
| `feedback` | What its motor can report. `none` if left out. | `none`, `position`, `position_and_load` | `none` |
| `zero_by_eye` | For a joint without ends to feel for: how it looks at 0, as something to do by hand. | text | `Turn the hand until one finger is straight above the other.` |

### `actuator`

In `joints` and `gripper`.

| Field | What it says | Allowed | Example |
|---|---|---|---|
| **`type`** | The kind of servo. | `pwm_servo`, `bus_servo` | `pwm_servo` |

### `type: pwm_servo`

A hobby servo on a pin of the board, or on a channel of a PCA9685 servo board.

| Field | What it says | Allowed | Example |
|---|---|---|---|
| `pin` | Its pin, if it is wired to the board itself. Give this or `channel`. | a whole number from 0 to 48 | `13` |
| `channel` | Its channel, if it is on a PCA9685. | a whole number from 0 to 15 | `0` |
| `pulse_us` | The shortest and the longest pulse that it takes, in microseconds. `[500, 2500]` if left out. | two numbers | `[500, 2500]` |
| `travel_deg` | How far it turns from one to the other. `180` if left out. | a number above 0 | `180` |

### `type: bus_servo`

A smart servo with an ID, sharing one cable with the others.

| Field | What it says | Allowed | Example |
|---|---|---|---|
| **`id`** | Its number on the shared cable. | a whole number from 1 to 253 | `1` |
| **`model`** | So far there is only this one. | `sts3215` | `sts3215` |
| `max_torque_percent` | How much of its strength the servo may use. `100` if left out. | a whole number from 1 to 100 | `50` |

## `gripper`

Two fingers. What a skill sees is a number from 0 (closed) to 1 (open).

| Field | What it says | Allowed | Example |
|---|---|---|---|
| **`type`** | `parallel`: both fingers slide together. `pivot`: one finger is fixed and the other swings towards it, from the tool's +y side. | `parallel`, `pivot` | `parallel` |
| **`joint`** | The joint in the geometry file that moves the fingers. | text | `finger` |
| `actuator` | Its servo, if the backend is `serial_bus` or `firmware`. | It has [these fields](#actuator) |  |
| `open_deg` | Where that joint is when the gripper is wide open. | a number | `60` |
| `closed_deg` | Where it is when the fingers touch. | a number | `5` |
| `open_mm` | The same for a joint that slides instead of turning. | a number | `30` |
| `closed_mm` | The same for a joint that slides instead of turning. | a number | `0` |
| **`max_opening_mm`** | How far apart the fingers are when it is wide open. | a number above 0 | `55` |
| `seconds_to_close` | How long it takes to close. `0.8` if left out. | a number above 0, up to 10 | `0.8` |
| `feedback` | What its motor can report. `none` if left out. | `none`, `position`, `position_and_load` | `none` |

## `cameras`

| Field | What it says | Allowed | Example |
|---|---|---|---|
| **`role`** | What it is for. A skill asks for a camera with this word. | text | `front` |
| **`mount`** | `fixed` stands beside the arm. `wrist` moves with the gripper. | `fixed`, `wrist` | `fixed` |
| `min_width` | How many pixels wide its pictures are. `640` if left out. | a whole number from 160 to 4096 | `640` |
| `min_height` | How many pixels high they are. `480` if left out. | a whole number from 120 to 4096 | `480` |

## `limits`

| Field | What it says | Allowed | Example |
|---|---|---|---|
| **`payload_g`** | How much it can carry. | a number, 0 or more | `100` |
| **`payload_source`** | Where the payload number comes from. Users always see this. | `estimated`, `measured`, `manufacturer` | `estimated` |
| **`max_tool_speed_mps`** | How many metres the hand may move in a second. | a number above 0, up to 1 | `0.25` |
| **`workspace_mm`** | Where the hand may be. | It has [these fields](#workspace_mm) |  |

### `workspace_mm`

In `limits`. A box, in the base frame, that the tool never leaves.

| Field | What it says | Allowed | Example |
|---|---|---|---|
| **`min`** | The lowest x, y and z. | three numbers | `[50, -250, 0]` |
| **`max`** | The highest x, y and z. | three numbers | `[280, 250, 300]` |

[The same for programs](schemas/profile.schema.json) is a JSON Schema. Many editors can check and complete a file with it.
