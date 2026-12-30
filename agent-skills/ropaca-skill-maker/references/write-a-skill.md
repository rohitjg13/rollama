# Write a robot skill

New here? [Your first robot skill in 10 minutes](https://github.com/rohitjg13/ropaca/blob/main/docs/first-skill.md) is the quick way in. This page explains the rest.

A robot skill is a folder with three files, and it can be anywhere. `ropaca skill new my-skill` makes one that already
runs, and with `--from pick-cube` it begins as a copy of that one. The one on this page points at something on the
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
have a `min` and a `max`. [This page](https://github.com/rohitjg13/ropaca/blob/main/docs/skill-yaml.md) lists all fields.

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
when something goes wrong in only one scene out of twenty. `ropaca logs 7` says what happened in run 7 and where
everything ended up, and `ropaca replay 7 --headless --picture end.png` makes a picture of the end.

## What a robot skill can do

Positions are in metres. The origin is on the table under the arm's first axis, +x points forward, +y
left and +z up. Speeds go from 0 to 1, where 1 is as fast as the arm is allowed to go.

| | |
|---|---|
| `ctx.vision.find("red cube")` | The nearest match, or `None`. What it is like is [below](#what-you-get-back) |
| `ctx.vision.find_all(...)`, `is_visible(...)`, `image("front")` | Every match, yes or no, or the picture itself |
| `ctx.grasp.top_down(target)` | Where this arm's hand should go to pick it up |
| `ctx.arm.can_reach(pose_or_grasp)` | Whether `move_to` would work from here, without moving |
| `ctx.arm.move_above(...)`, `move_to(...)`, `move_line(...)` | Go 6 cm above it, to it, or to it in a straight line |
| `ctx.arm.lift(0.06)`, `home()`, `pose` | Straight up, back to rest, and where the hand is now |
| `ctx.arm.put_down((0.2, 0.1))` | Put what the hand holds there, let go and come up |
| `ctx.arm.put_down(target)` | The same, on top of another thing |
| `ctx.arm.push(target, (0.2, 0.1))` | Push it over the table until its middle is there |
| `ctx.arm.press(target)` | Press on it from above with closed fingers, and come up |
| `ctx.arm.draw([(0.2, 0), (0.25, 0)])` | Draw one line through these points with a pen. A robot skill can draw several |
| `ctx.gripper.open()`, `close()`, `set(0.5)` | 0 is closed and 1 is as wide as it goes, on every arm |
| `ctx.gripper.is_holding()` | `True`, `False`, or `None` if this arm can't tell |
| `ctx.robot` | Facts, such as `reach` and `max_opening` |
| `ctx.wait(1)`, `ctx.log("...")` | Seconds of the arm's own time, and a line for `ropaca logs` |
| `ctx.time` | Seconds since the run began, for things that have to happen on a beat. Needs `sdk: ">=0.1.2,<0.2"` |

A `Pose` can also say which way the hand points. `Pose(position=(x, y, z), rotation=(0, 1, 0, 0))` points
straight down, with the fingers closing from side to side. The four numbers are a quaternion with its
real part first, as in the [conventions](https://github.com/rohitjg13/ropaca/blob/main/docs/conventions.md). Without a rotation, the arm chooses.

What you `print` isn't shown anywhere, so use `ctx.log`.

ropaca can recognise a red, orange, yellow, green, blue or purple `cube`, `block`, `ball` or `button`. It tells things
apart by their colour, so two of the same colour that touch each other look like one strange thing, and it finds
neither. That also happens if one hides too much of the other, because the camera looks down at an angle: with nine cubes
of 24 mm in a square, it missed some in 39 of 40 pictures with 4 cm from one middle to the next, in 12 with 4.5 cm, and in
none with 5 cm. In simulation, what it sees is typically 3 to 6 mm off, and sometimes a centimetre. So leave 1 or 2 cm of room wherever
something has to fit. But everything in one picture is off by nearly the same, within a millimetre or two. So your robot skill can tell
much better how things lie to each other, for example whether three of them are in line.

### What you get back

- A **target**, from `find`: `position` (its middle), `size` (length, width and height), `turn` (of its length, in
  radians, anticlockwise from straight ahead), `colour` and `shape`.
- A **grasp**, from `top_down`: `pose`, `width`, which is how wide the thing is between the fingers, and `opening`, which is
  how far open the hand may be there. You can give a grasp to everything that wants a pose.
- A **pose**: `position` and `rotation`. `pose.moved(z=0.05)` is the same one, 5 cm higher.

Where it has a choice, the hand keeps clear of other things. Where it has none, it opens only a little, also after
`ctx.gripper.open()`. But ropaca only knows of the things that your robot skill has looked for. So before it picks up or
puts down something in a crowd, look for what stands around there, too. And give the whole grasp to `move_above` and
`move_to`, because its `pose` alone doesn't say how far the hand may open.

### When something can't be done

If the arm can't do something, the call raises `Refused`, with a `code`. You can catch it and try something else. If
you don't, the run ends as a failure, with the reason. Your own `ctx.fail("...", "why")` takes the same codes:
`object_not_found`, `out_of_reach`, `grasp_missed`, `dropped`, `collision_risk`, `timeout`, `stopped_by_user` and
`hardware_fault`.

`push`, `press` and `draw` plan the whole step before the arm begins it. So if there is no way to do it, nothing has
moved yet. An arm can push things to fewer places than it can pick them up from, above all close to its own
base.

### Setting the table

| In `scene.py` | |
|---|---|
| `world.place("red cube")` | Something at a random spot where this arm can use it, turned at random |
| `world.place("red cube", size=0.03, at=(0.2, 0.1), turn=0.5)` | 3 cm wide, exactly there, and turned by half a radian |
| `world.keep_free((0.2, 0.1))` | Nothing that you place at random after this gets in the way there |
| `world.give_pen("blue")` | The hand holds a pen from the beginning. It sticks out 4 cm beyond the fingers |
| `world.random` | For your own chance, such as `world.random.choice(...)`. It repeats with the seed |

Without a `size`, a button is 35 mm wide and everything else 25 mm.

A real pen for `draw` has to stick out as far as you say: 4 cm, or 3 with `ctx.arm.draw(points, pen=0.03)`. If it is
longer than that, the arm presses it into the table. `draw` goes at most as fast as you say. An arm that can't stay on the line at that speed goes
slower by itself, so you don't have to choose a speed for every arm. Only `draw` knows about the pen. In all other movements, keep the
hand far enough above the table yourself. Drawing with a real pen is untested on hardware, like everything else.

## Three rules

**Don't mention the arm.** No joint numbers, no servo angles, no lengths that only suit your own. Ask
`ctx.robot.reach`, or let `ctx.grasp` work it out. That is what lets your robot skill run on an arm you have
never seen.

**Say what you need.** If the hand has to work straight down between 17 and 30 cm away, write that
[under `requires`](#what-an-arm-must-be-able-to-do). Then ropaca can refuse an arm that can't do it, before it moves.

**Don't judge yourself.** End with `ctx.check_success()`. ropaca does its own check anyway, the one that
`skill.yaml` names. Only the first answer counts, so asking again after another try doesn't help. To find out
on the way whether something is in the hand, use `ctx.gripper.is_holding()`.

## What an arm must be able to do

`requires` in `skill.yaml` lists it. Only `min_joints` has to be there.

```yaml
requires:
  min_joints: 5            # 5 can hold something from above. 3 are enough to wave
  gripper: {type: two_finger, min_opening_mm: 35}
  payload_g: 30            # how heavy the heaviest thing is
  region:                  # where the hand has to work
    shape: table_arc
    radius_mm: [170, 300]  # from the middle of the base
    angle_deg: [-45, 45]   # from the arm's right to its left
    height_mm: [0, 60]
    approach: down         # or any
  cameras:
    - {role: front}
```

`world.place` puts things only where this region is, or anywhere within the arm's reach if there is none. That can be
80 cm away for a large arm. So a robot skill for many arms should name one.

In simulation, the five arms that we have measured this on (SO-101, WidowX, ReactorX, Panda and Gen3 lite) manage this:

| | Forward | To each side |
|---|---|---|
| Pick up a 25 mm cube, and put it down | 16 to 28 cm | up to 16 cm |
| Draw | 18 to 28 cm | up to 12 cm |

To move a cube, the arms need 10 to 30 seconds, and large ones aren't the fastest. Think of that when you choose
`timeout_s`.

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
| `buttons_pressed` | the arm pressed exactly these buttons, in this order | `order: [red button, blue button, red button]` |
| `lines_drawn` | there is a line wherever one should be, and nowhere else. 5 mm off is still fine, or less if you say so | `drawings:`, see below |

In a row, the same thing can be named three times, if three of it are there. An area has to be larger than what goes
into it: turned by 45 degrees, a cube is 1.4 times as wide as it is long, and the camera's error comes on top. For an
area, a stack and a row, the arm also has to have let go. An option in braces stands for what the user asked for, as in
`object: "{object}"`. Areas are rectangles in millimetres, measured from the middle of the arm's base:

```yaml
success:
  check: object_in_area
  areas:
    red cube: {x_mm: [150, 250], y_mm: [50, 150]}    # forward, and to the left
    blue cube: {x_mm: [150, 250], y_mm: [-150, -50]}  # and to the right
  timeout_s: 60
```

If one of these things isn't there, the run failed. For a robot skill that sorts whatever it finds, add
`some_may_be_missing: true` beside `areas`. Then only what was there at the start counts, and there has to be at least
one of them. Something that falls off the table on the way is still a failure.

A drawing is a list of lines, and each line goes through points in the same millimetres. If there are several drawings,
`drawing` says which one is right, for example the one that the user asked for:

```yaml
  check: lines_drawn
  drawings:
    corner: [[[200, 0], [250, 0], [250, 40]]]
    cross: [[[200, 0], [240, 0]], [[220, -20], [220, 20]]]
  drawing: "{shape}"    # an option that allows only `corner` and `cross`, with `choices`
  within_mm: 2          # if 5 mm off is too much. It can't be more than 5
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

If your robot skill has options, agree to each choice that you want to test, and test each of them.

A clip of one run shows people what it does. This one moves in a browser and on GitHub. The README, the licence and
`clip.png` don't count as changes, so you can add the results to the README afterwards.

```bash
ropaca replay 7 --headless --clip ./point-at/clip.png
```

This helps honest people not to fool themselves. It can't stop anyone who wants to cheat on their own computer.

## A longer example

This one puts two cubes in their places. It works like most robot skills that carry something: look, act, and look
again. If something went wrong, it tries once more.

`sort-two/skill.yaml`:

```yaml
schema_version: 1
name: sort-two
version: 0.1.0
description: "Put the red cube on the left and the blue one on the right"
license: Apache-2.0
kind: coded
sdk: ">=0.1.1,<0.2"

requires:
  min_joints: 5
  gripper: {type: two_finger, min_opening_mm: 35}
  payload_g: 30
  region: {shape: table_arc, radius_mm: [170, 300], height_mm: [0, 60], approach: down}
  cameras:
    - {role: front}

setup:
  text: "Put a red and a blue cube on the table, 17 to 30 cm in front of the arm. Leave their places free."

simulation:
  supported: true
  scene: scene.py

success:
  check: object_in_area
  areas:
    red cube: {x_mm: [180, 260], y_mm: [80, 160]}
    blue cube: {x_mm: [180, 260], y_mm: [-160, -80]}
  timeout_s: 120
```

`sort-two/scene.py` keeps both places free. Without that, a cube sometimes lies where the other one should go:

```python
from ropaca.sdk import World, scene


@scene
def two_cubes(world: World) -> None:
    world.keep_free((0.22, 0.12))
    world.keep_free((0.22, -0.12))
    world.place("red cube")
    world.place("blue cube")
```

`sort-two/skill.py`:

```python
import math

from ropaca.sdk import Context, Result, skill

PLACES = {"red cube": (0.22, 0.12), "blue cube": (0.22, -0.12)}


@skill
def sort_two(ctx: Context) -> Result:
    for thing, place in PLACES.items():
        for _ in range(3):
            target = ctx.vision.find(thing)
            if target is None:
                return ctx.fail("object_not_found", f"I can't see a {thing}.")
            if math.dist(target.position[:2], place) < 0.02:
                break
            grasp = ctx.grasp.top_down(target)
            ctx.gripper.open()
            ctx.arm.move_above(grasp)
            ctx.arm.move_to(grasp)
            ctx.gripper.close()
            if ctx.gripper.is_holding() is not False:  # None means that this arm can't tell
                ctx.arm.put_down(place)
            ctx.arm.home()  # out of the camera's way, before it looks again
    return ctx.check_success()
```

In 100 simulated scenes on each of five arms, it worked 99 times on a Franka Panda and every time on the four others. Nobody has
tried it on a real arm.

## Good to know

- `skill.py` and `scene.py` can't import each other. What both need goes in a third file, which then counts as part
  of the scene.
- A trial doesn't count if everything already is as it should be before the arm has moved.
- If `scene.py` leaves nothing to chance, 100 trials are nearly the same trial 100 times. Say so beside the result.
- Your code runs in a process of its own. If it crashes or hangs, the arm still stops safely.
- That is no protection against bad intentions. A robot skill can read your files like any other program, so
  only run robot skills you trust.
- Working in simulation says little about a real arm. Only trials on a real arm do.
