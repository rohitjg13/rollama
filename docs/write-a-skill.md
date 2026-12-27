# Write a robot skill

A robot skill is a folder with three files, and it can be anywhere. This one points at something on the
table. You can copy it as it is, and it needs no robot.

`point-at/skill.yaml` says what the robot skill needs and which options it takes:

```yaml
schema_version: 1
name: point-at
version: 0.1.0
description: "Point at something on the table"
license: Apache-2.0
kind: coded
sdk: ">=0.1,<0.2"

requires:
  min_joints: 4
  cameras:
    - {role: front}

params:
  object: {type: string, required: true, help: 'What to point at, such as "red cube"'}

simulation:
  supported: true
  scene: scene.py

success:
  check: completed
  timeout_s: 20
```

`kind: coded` means that you write the movements yourself, and `sdk` says which versions of ropaca the robot
skill is written for. After `timeout_s` seconds the run ends as a failure, wherever it is. An option can be
a `string`, an `integer`, a `number` or a `boolean`. It has `required: true` or a `default`, and numbers can
have a `min` and a `max`.

`point-at/skill.py` does the work:

```python
from ropaca.sdk import Context, Pose, Result, skill


@skill
def point_at(ctx: Context, object: str) -> Result:
    target = ctx.vision.find(object)
    if target is None:
        return ctx.fail("object_not_found", f"I can't see a {object}.")

    x, y, z = target.position
    ctx.gripper.close()
    ctx.arm.move_to(Pose(position=(x, y, z + 0.08)))
    ctx.wait(1)
    return ctx.check_success()
```

`point-at/scene.py` sets the table for a simulated run. It gets the same options as the robot skill, all of
them:

```python
from ropaca.sdk import World, scene


@scene
def two_things(world: World, object: str) -> None:
    world.place(object)
    world.place("yellow ball")
```

Try it from the folder that contains `point-at`. With `--sim`, everything runs on a simulated SO-101. **If you
have set up a real arm, leaving out `--sim` moves that one.**

```bash
ropaca check ./point-at
ropaca run ./point-at --object "red cube" --sim
ropaca test ./point-at --object "red cube" --trials 20 --sim
```

If your computer doesn't know the command `ropaca`, run `uv tool update-shell` and open a new terminal. If you
work on a copy of our repository, write `uv run --no-dev ropaca` in its folder instead.

`run` prints the seed of its scene. `--seed` with that number gives the same scene again, which helps
when something goes wrong in only one scene out of twenty.

## What a robot skill can do

Positions are in metres. The origin is on the table under the arm's first axis, +x points forward, +y
left and +z up. Speeds go from 0 to 1, where 1 is as fast as the arm is allowed to go.

| | |
|---|---|
| `ctx.vision.find("red cube")` | The nearest match, or `None`. It has a `position`, `size` and `turn` |
| `ctx.vision.find_all(...)`, `is_visible(...)`, `image("front")` | Every match, yes or no, or the picture itself |
| `ctx.grasp.top_down(target)` | Where this arm's hand should go to pick it up |
| `ctx.arm.can_reach(pose_or_grasp)` | Yes or no, without moving |
| `ctx.arm.move_above(...)`, `move_to(...)`, `move_line(...)` | Go above it, to it, or to it in a straight line |
| `ctx.arm.lift(0.06)`, `home()`, `pose` | Straight up, back to rest, and where the hand is now |
| `ctx.gripper.open()`, `close()`, `set(0.5)` | 0 is closed and 1 is open, on every arm |
| `ctx.gripper.is_holding()` | `True`, `False`, or `None` if this arm can't tell |
| `ctx.robot` | Facts, such as `reach` and `max_opening` |
| `ctx.wait(1)`, `ctx.log("...")` | Seconds of the arm's own time, and a line for `ropaca logs` |

A `Pose` can also say which way the hand points. `Pose(position=(x, y, z), rotation=(0, 1, 0, 0))` points
straight down, with the fingers closing from side to side. The four numbers are a quaternion with its
real part first, as in the [conventions](conventions.md). Without a rotation, the arm chooses.

What you `print` isn't shown anywhere, so use `ctx.log`.

ropaca can recognise a red, orange, yellow, green, blue or purple `cube`, `block` or `ball`.

If the arm can't do something, the call raises `Refused`. You can catch it and try something else. If
you don't, the run ends as a failure, with the reason.

## Three rules

**Don't mention the arm.** No joint numbers, no servo angles, no lengths that only suit your own. Ask
`ctx.robot.reach`, or let `ctx.grasp` work it out. That is what lets your robot skill run on an arm you have
never seen.

**Say what you need.** If the hand has to work straight down between 17 and 30 cm away, write that
under `requires`, as [pick-cube](../skills/pick-cube/skill.yaml) does. Then ropaca can refuse an arm
that can't do it, before it moves.

**Don't judge yourself.** End with `ctx.check_success()`. ropaca does its own check anyway, the one that
`skill.yaml` names. Only the first answer counts, so asking again after another try doesn't help. To find out
on the way whether something is in the hand, use `ctx.gripper.is_holding()`.

## How ropaca tells whether it worked

Under `success`, name one of these checks. They go by where things really are at the end of a simulated run.

| `check` | It worked if | What to add |
|---|---|---|
| `completed` | your robot skill ran to its end. This says nothing about what it did, so claim no more | |
| `object_lifted` | the arm holds the thing at least 3 cm higher than it was | `object: red cube` |
| `object_in_area` | everything you name lies completely in its area | `areas:`, see below |
| `objects_stacked` | they stand on each other | `order: [blue cube, red cube]`, from the bottom up |
| `objects_in_row` | they lie in a straight line, at most 12 cm from one to the next | `objects: [red cube, green cube, blue cube]` |
| `objects_touched` | the arm touched them for the first time in this order, and nothing else | `order: [red cube, green cube]` |

For the three in the middle, the arm also has to have let go. An option in braces stands for what the user asked
for, as in `object: "{object}"`. Areas are rectangles in millimetres, measured from the middle of the arm's base:

```yaml
success:
  check: object_in_area
  areas:
    red cube: {x_mm: [150, 250], y_mm: [50, 150]}    # forward, and to the left
    blue cube: {x_mm: [150, 250], y_mm: [-150, -50]}  # and to the right
  timeout_s: 60
```

A real arm can't see where things really are. With `object_lifted` it feels whether something is between its
fingers, if it can. In all other cases, ropaca says what to look for and asks you whether it worked.

## Show how well it works

While you improve a robot skill, you see the same scenes again and again, and you may end up with one that only works
there. A final test shows what it can do in new ones. First agree to what is being tested:

```bash
ropaca skill scene ./point-at --object "red cube"            # makes a picture of four scenes
ropaca skill scene ./point-at --object "red cube" --approve  # that is what you want
```

From then on, change only `skill.py`. If the scenes, the check or the options change, `ropaca test` says so, and you
have to agree again before a final test.

```bash
ropaca test ./point-at --object "red cube" --final --sim
```

That is 100 trials, in scenes that ropaca draws anew and that this robot skill has never seen. ropaca lists every
final test there has been, also the bad ones and those that you stopped, and does at most three on each arm. All of
it is simulated. It says nothing about a real arm.

This helps honest people not to fool themselves. It can't stop anyone who wants to cheat on their own computer.

## Good to know

- `skill.py` and `scene.py` can't import each other. What both need goes in a third file, which then counts as part
  of the scene.
- A trial doesn't count if everything already is as it should be before the arm has moved.
- Your code runs in a process of its own. If it crashes or hangs, the arm still stops safely.
- That is no protection against bad intentions. A robot skill can read your files like any other program, so
  only run robot skills you trust.
- Working in simulation says little about a real arm. Only trials on a real arm do.
