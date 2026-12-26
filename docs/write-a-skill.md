# Write a skill

A skill is a folder with three files, and it can be anywhere. This one points at something on the table.
You can copy it as it is, and it needs no robot.

`point-at/skill.yaml` says what the skill needs and which options it takes:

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

`kind: coded` means that you write the movements yourself, and `sdk` says which versions of rollama the
skill is written for. After `timeout_s` seconds the run ends as a failure, wherever it is. An option can
be a `string`, an `integer`, a `number` or a `boolean`. It has `required: true` or a `default`, and
numbers can have a `min` and a `max`.

`point-at/skill.py` does the work:

```python
from rollama.sdk import Context, Pose, Result, skill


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

`point-at/scene.py` sets the table for a simulated run. It gets the same options as the skill, all of
them:

```python
from rollama.sdk import World, scene


@scene
def two_things(world: World, object: str) -> None:
    world.place(object)
    world.place("yellow ball")
```

Try it from the folder above. No arm is built in yet, so the first line picks the one that rollama's own
tests use. Change its path to where your copy of the repository is.

```bash
export ROLLAMA_ARM=~/rollama/tests/arms/sketch
rollama check ./point-at
rollama run ./point-at --object "red cube"
rollama test ./point-at --object "red cube" --trials 20
```

If your computer doesn't know the command `rollama`, write
`uv run --no-dev --project ~/rollama rollama` instead.

`run` prints the seed of its scene. `--seed` with that number gives the same scene again, which helps
when something goes wrong in only one scene out of twenty.

## What a skill can do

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
| `ctx.wait(1)`, `ctx.log("...")` | Seconds of the arm's own time, and a line for `rollama logs` |

A `Pose` can also say which way the hand points. `Pose(position=(x, y, z), rotation=(0, 1, 0, 0))` points
straight down, with the fingers closing from side to side. The four numbers are a quaternion with its
real part first, as in the [conventions](conventions.md). Without a rotation, the arm chooses.

What you `print` isn't shown anywhere, so use `ctx.log`.

rollama can recognise a red, orange, yellow, green, blue or purple `cube`, `block` or `ball`.

If the arm can't do something, the call raises `Refused`. You can catch it and try something else. If
you don't, the run ends as a failure, with the reason.

## Three rules

**Don't mention the arm.** No joint numbers, no servo angles, no lengths that only suit your own. Ask
`ctx.robot.reach`, or let `ctx.grasp` work it out. That is what lets your skill run on an arm you have
never seen.

**Say what you need.** If the hand has to work straight down between 17 and 30 cm away, write that
under `requires`, as [pick-cube](../skills/pick-cube/skill.yaml) does. Then rollama can refuse an arm
that can't do it, before it moves.

**Don't judge yourself.** End with `ctx.check_success()`. rollama does its own check anyway: with
`object_lifted` it looks where the object really is, or whether the gripper still holds it. With
`completed` it only knows that your skill ran to its end, so claim no more than that.

## Good to know

- Your code runs in a process of its own. If it crashes or hangs, the arm still stops safely.
- That is no protection against bad intentions. A skill can read your files like any other program, so
  only run skills you trust.
- Working in simulation says little about a real arm. Only trials on a real arm do.
