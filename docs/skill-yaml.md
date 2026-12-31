# The fields of skill.yaml

`skill.yaml` says what a robot skill needs. [Write a robot skill](write-a-skill.md) is the place to begin, and this page is for looking things up. `ropaca check ./my-skill` says what is wrong in a file of yours, and how to correct it.

Fields in **bold** have to be there, and you can leave out the others. The end of a name is its unit: `_mm` is millimetres, `_deg` degrees, `_g` grams, and `_s` seconds.

This one, for example, belongs to `pick-cube`:

```yaml
schema_version: 1
name: pick-cube
version: 0.2.0
description: "Pick up a coloured cube"
license: Apache-2.0
kind: coded
sdk: ">=0.1,<0.2"
tags: [pick, beginner]

requires:
  min_joints: 5
  gripper: {type: two_finger, min_opening_mm: 35}
  payload_g: 30
  region:                      # where the hand must be able to work
    shape: table_arc
    radius_mm: [170, 300]
    angle_deg: [-45, 45]
    height_mm: [0, 60]
    approach: down
    tilt_tolerance_deg: 15
  cameras:
    - {role: front, min_width: 640, min_height: 480}

params:
  object: {type: string, required: true, help: 'What to pick up, such as "red cube"'}
  speed: {type: number, default: 0.5, min: 0.1, max: 1.0, help: "From 0.1 (slow) to 1 (as fast as the arm may go)"}

setup:
  text: "Put a cube of 2 to 3 cm on the table, 17 to 30 cm in front of the arm."

simulation:
  supported: true
  scene: scene.py

success:
  check: object_lifted
  object: "{object}"
  timeout_s: 30
```

## At the top

| Field | What it says | Allowed | Example |
|---|---|---|---|
| **`kind`** | `coded`: a program in `skill.py`. `learned`: a neural network. | `coded`, `learned` | `coded` |
| **`schema_version`** | Of this format. So far there is only 1. | `1` | `1` |
| **`name`** | Lower-case letters, digits and single hyphens. | text | `pick-cube` |
| **`version`** | Three numbers, such as 1.0.0. Every change that others get needs a higher one. | text | `0.1.0` |
| **`description`** | What it does, in one line. | text | `Pick up a coloured cube` |
| **`license`** | An SPDX licence name. It says what others may do with the skill. | text | `Apache-2.0` |
| **`sdk`** | Which SDK versions it works with. The SDK is what `skill.py` imports, and has a version of its own. | text | `'>=0.1,<0.2'` |
| `tags` | Words that a search finds it by. | a list of texts | `[pick, fun]` |
| **`requires`** | What an arm must have. | It has [these fields](#requires) |  |
| `params` | Its options, by name. `drop_height` becomes `--drop-height`. | By name. Each has [these fields](#params) |  |
| `setup` | What people do before it runs on a real arm. | It has [these fields](#setup) |  |
| **`simulation`** | Whether and how it is simulated. | It has [these fields](#simulation) |  |
| **`success`** | How to tell whether it worked. | It has [these fields](#success) |  |

### `kind: coded`

A skill written in Python, in `skill.py` beside this file.

### `kind: learned`

A skill that runs a trained neural network.

| Field | What it says | Allowed | Example |
|---|---|---|---|
| **`action`** | What the network's answers mean. | It has [these fields](#action) |  |
| **`model`** | The network itself. | It has [these fields](#model) |  |
| **`trained_on`** | What it has learned from. | It has [these fields](#trained_on) |  |
| `tested_on` | From a kind of arm to how often the skill worked there, only in simulation. With `space: ee`, it may move a real arm of a kind that it didn't learn on if it worked in at least half of 20 or more trials, here or in the user's own. | as in the example | `{my-arm: {successes: 62, trials: 100}}` |
| `finetune` | What to know before training it further. | It has [these fields](#finetune) |  |

## `requires`

| Field | What it says | Allowed | Example |
|---|---|---|---|
| **`min_joints`** | How many joints the arm has at least, without the gripper. | a whole number from 2 to 8 | `5` |
| `gripper` | What the gripper has to be like, if the skill needs one. | It has [these fields](#gripper) |  |
| `payload_g` | How heavy the heaviest thing is. `0` if left out. | a number, 0 or more | `30` |
| `region` | Where the hand must be able to work. | It has [these fields](#region) |  |
| `cameras` | The cameras that it looks through. | A list. Each has [these fields](#cameras) |  |
| `feedback` | What the arm's motors must be able to report, at least. `none` if left out. | `none`, `position`, `position_and_load` | `none` |
| `compute` | What the computer needs. | It has [these fields](#compute) |  |

### `gripper`

In `requires`.

| Field | What it says | Allowed | Example |
|---|---|---|---|
| `type` | `two_finger` accepts any gripper that holds things between two fingers. Ask for `parallel` or `pivot` only if the skill depends on how the fingers move. `two_finger` if left out. | `two_finger`, `parallel`, `pivot` | `two_finger` |
| **`min_opening_mm`** | How far the fingers have to open. | a number above 0 | `35` |

### `region`

In `requires`. Where the tool must be able to work: part of a ring on the table, in front of the arm.

| Field | What it says | Allowed | Example |
|---|---|---|---|
| **`shape`** | So far there is only this one. | `table_arc` | `table_arc` |
| **`radius_mm`** | From and to how far away, from the middle of the arm's base. | two numbers | `[170, 300]` |
| `angle_deg` | From the arm's right (negative) to its left. `[-45, 45]` if left out. | two numbers | `[-45, 45]` |
| **`height_mm`** | From and to how high above the table. | two numbers | `[0, 80]` |
| **`approach`** | Which way the gripper must point. | `down`, `any` | `down` |
| `tilt_tolerance_deg` | How far the gripper may lean away from the angle that the skill asks for. `15` if left out. | a number from 0 to 90 | `15` |

### `cameras`

In `requires`.

| Field | What it says | Allowed | Example |
|---|---|---|---|
| **`role`** | What the camera is for. The arm's profile has to use the same word. | text | `front` |
| `min_width` | How many pixels wide its pictures are, at least. `640` if left out. | a whole number, 1 or more | `640` |
| `min_height` | How many pixels high they are, at least. `480` if left out. | a whole number, 1 or more | `480` |

### `compute`

In `requires`.

| Field | What it says | Allowed | Example |
|---|---|---|---|
| `ram_gb` | How much memory the computer needs. `2` if left out. | a number above 0 | `2` |
| `gpu` | Whether a GPU is needed. `none` if left out. | `none`, `helpful`, `required` | `none` |

## `params`

An option of the skill. It becomes a command-line option.

| Field | What it says | Allowed | Example |
|---|---|---|---|
| **`type`** | Text, any number, a whole number, or yes and no. | `string`, `number`, `integer`, `boolean` | `string` |
| `required` | Whether nobody can leave it out. `false` if left out. | `true` or `false` | `false` |
| `default` | What it is if someone leaves it out. Without `required`, it has to be there. | a value of that type | `0.5` |
| `min` | The smallest number that is allowed. | a number | `0.1` |
| `max` | The largest number that is allowed. | a number | `1.0` |
| `choices` | Only for a `string`: the texts that are allowed. | a list of texts | `[star, heart]` |
| **`help`** | What it does. `--help` shows this. | text | `What to pick up` |

## `setup`

Shown to the user before the skill runs.

| Field | What it says | Allowed | Example |
|---|---|---|---|
| **`text`** | What to do first, in words. | text | `Put a cube of 2 to 3 cm on the table.` |
| `image` | A picture of that, in the skill's folder. Nothing shows it yet. | text | `table.png` |

## `simulation`

| Field | What it says | Allowed | Example |
|---|---|---|---|
| **`supported`** | Whether the skill can be simulated. | `true` or `false` | `true` |
| `scene` | The file that sets the table. It has to be there if `supported` is true. | text | `scene.py` |

## `success`

How to tell whether it worked.

| Field | What it says | Allowed | Example |
|---|---|---|---|
| **`check`** | What has to be true at the end. | `completed`, `object_lifted`, `object_in_area`, `objects_stacked`, `objects_in_row`, `objects_touched`, `buttons_pressed`, `lines_drawn` | `completed` |
| **`timeout_s`** | After this many seconds the run ends as a failure, wherever it is. | a number above 0, up to 600 | `30` |

### `check: completed`

The skill ran to its end. That is all this says.

### `check: object_lifted`

The arm holds it up.

| Field | What it says | Allowed | Example |
|---|---|---|---|
| **`object`** | A thing, or an option of the skill that names one. | text | `red cube` |

### `check: object_in_area`

Everything that is named here lies completely in its area, and the arm has let go of it.

| Field | What it says | Allowed | Example |
|---|---|---|---|
| **`areas`** | Each thing, and the rectangle where it belongs. | By name. Each has [these fields](#areas-and-area) |  |
| `some_may_be_missing` | Whether it is fine if some of them, but not all, aren't there when the run begins. `false` if left out. | `true` or `false` | `false` |

### `check: objects_stacked`

They stand on each other, and the arm has let go of them.

| Field | What it says | Allowed | Example |
|---|---|---|---|
| **`order`** | From the bottom up. | a list of at least 2 texts | `[blue cube, red cube]` |

### `check: objects_in_row`

They lie in a straight line, close together, and the arm has let go of them.

| Field | What it says | Allowed | Example |
|---|---|---|---|
| **`objects`** | In any order. Name each one. | a list of at least 3 texts | `[red cube, green cube, blue cube]` |

### `check: objects_touched`

The arm touched them for the first time in this order, and touched nothing else.

| Field | What it says | Allowed | Example |
|---|---|---|---|
| **`order`** | The first to be touched comes first. | a list of texts | `[red cube, green cube]` |

### `check: buttons_pressed`

The arm pressed them in this order, each as often as it is named, and no others.

| Field | What it says | Allowed | Example |
|---|---|---|---|
| **`order`** | The first to be pressed comes first. The same one can come again. | a list of texts | `[red button]` |

### `check: lines_drawn`

There is a line on the table wherever one should be, and nowhere else.

| Field | What it says | Allowed | Example |
|---|---|---|---|
| **`drawings`** | Each drawing has a name and one or more lines. A line goes through points in millimetres: forward from the middle of the arm's base, and to its left. | as in the example | `{corner: [[[200, 0], [250, 0], [250, 40]]]}` |
| `drawing` | The name of the right one, or an option of the skill with that name. Only needed if there are several. | text | `'{shape}'` |
| `within_mm` | How far a line may be from where it should be. At most 5. `5` if left out. | a number above 0, up to 5 | `5` |

### `areas` and `area`

In `check: object_in_area` and `trained_on`. A rectangle on the table. The middle of the arm's base is 0, 0.

| Field | What it says | Allowed | Example |
|---|---|---|---|
| **`x_mm`** | Forward from the arm. | two numbers | `[150, 250]` |
| **`y_mm`** | To its left, and negative to its right. | two numbers | `[50, 150]` |

## `action`

In `kind: learned`. What a policy's numbers mean. See [the conventions](conventions.md).

| Field | What it says | Allowed | Example |
|---|---|---|---|
| **`space`** | `joint`: angles of the joints. `ee`: where the hand goes, which can mean the same on other arms. | `joint`, `ee` | `joint` |
| **`mode`** | `absolute`: where to go. `relative`: how far from where the arm was when the policy looked. `delta`: how far from the action before. So far, only `absolute` runs. | `absolute`, `relative`, `delta` | `absolute` |
| `frame` | Only for `ee`: what the numbers are measured from. So far, only `base` runs. | `base`, `tool` | `base` |
| `rotation` | Only for `ee`: how they say which way. `quarter_turn`: only how far the hand is turned about the vertical. After 90 degrees it looks the same again, as a cube does, and each arm takes the turn that is easiest for it. So far, only this one runs. | `rotvec`, `quarter_turn` | `quarter_turn` |
| `follows` | Only for `quarter_turn`: whether the hand's place goes along with a cube that a closing finger pushes. That matters for putting it down again, on arms like the SO-101, where only one finger moves. It has to be the same as in the examples. `false` if left out. | `true` or `false` | `false` |
| **`rate_hz`** | How many actions a second. | a number above 0, up to 50 | `10` |
| **`seconds`** | How long the policy moves the arm. It can't say itself that it is done. | a number above 0, up to 600 | `15` |

## `model`

In `kind: learned`.

| Field | What it says | Allowed | Example |
|---|---|---|---|
| **`runtime`** | What runs the network. So far there is only LeRobot. | `lerobot` | `lerobot` |
| **`policy`** | The kind of network. | text | `act` |
| **`weights`** | `owner/repository@` and a full commit hash on Hugging Face, or a folder inside the skill, such as `./weights`. | text | `./weights` |
| `joint_units` | Only for `space: joint`, and needed there. `percent` is -100 to 100 over each joint's range, as in older datasets. The gripper always goes from 0 (closed) to 100 (open). A joint is at 0 where the arm's profile says, which isn't where LeRobot's own calibration puts it. So far, `percent` doesn't run. | `degrees`, `radians`, `percent` | `degrees` |
| **`inputs`** | What the network gets. | It has [these fields](#inputs) |  |
| **`outputs`** | What comes out of it. | It has [these fields](#outputs) |  |

### `inputs`

In `model`.

| Field | What it says | Allowed | Example |
|---|---|---|---|
| **`images`** | From a camera's role to the name the policy knows it by. | as in the example | `{front: observation.images.front}` |
| **`state`** | The joints and `gripper` in the policy's input, in order. With `rotation: quarter_turn` it is always `[x, y, z, turn_cos, turn_sin, gripper]`. | a list of texts | `[base, shoulder, elbow, wrist, gripper]` |

### `outputs`

In `model`.

| Field | What it says | Allowed | Example |
|---|---|---|---|
| **`action`** | The same for the policy's output. | a list of texts | `[base, shoulder, elbow, wrist, gripper]` |

## `trained_on`

In `kind: learned`.

| Field | What it says | Allowed | Example |
|---|---|---|---|
| **`arms`** | The kinds of arm that made the examples. The skill only runs on these, but with `space: ee` it can try any arm that fits, in simulation. | a list of texts | `[so101]` |
| **`episodes`** | How many examples. | a whole number, 1 or more | `50` |
| **`simulated`** | Whether all its pictures came from a simulation. | `true` or `false` | `true` |
| `reference_images` | From a camera's role to a picture from the training, in the skill's folder. Before a run on a real arm, people see it over what their camera sees. | as in the example | `{front: front.png}` |
| `area` | Only for `space: ee`, and needed there: the part of the table that the network knows. It never gets the camera's own picture, but always one of this part, seen from in front and above, without the arm. | It has [these fields](#areas-and-area) |  |
| `remembers` | Only with an `area`. Whether its pictures showed what the arm hides as it was last seen, and not as an empty table. It has to be the same as in the examples. `false` if left out. | `true` or `false` | `false` |

## `finetune`

In `kind: learned`.

| Field | What it says | Allowed | Example |
|---|---|---|---|
| **`supported`** | Whether others may train it further. | `true` or `false` | `true` |
| `suggested_demos` | How many new examples that takes, if you know. Nothing shows it yet. | a whole number, 1 or more | `50` |

[The same for programs](schemas/skill.schema.json) is a JSON Schema. Many editors can check and complete a file with it.
