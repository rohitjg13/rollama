<p align="center"><img src="docs/assets/logo.svg" width="88" alt=""></p>
<h1 align="center">ropaca</h1>
<p align="center"><b>Run any robot skill with one command.</b><br>
On the arm you bought, the arm you built, or no arm at all.</p>

<p align="center"><img src="docs/assets/hero.gif" width="720"
alt="One command is typed, and a simulated robot arm picks up a red cube"></p>

```bash
uvx --from git+https://github.com/rohitjg13/ropaca ropaca demo
```

No robot, no GPU, no account. A simulated arm starts moving on your laptop. You need
[uv](https://docs.astral.sh/uv/) and Linux or a Mac with Apple silicon. Nobody has tried it on Windows.

**So far, "no arm at all" is the only one of the three that works.** Everything here runs in simulation.
[Real arms come next](ROADMAP.md).

## Run a skill

```bash
uv tool install git+https://github.com/rohitjg13/ropaca
ropaca run pick-cube --object "red cube"
```

The table looks different every time, and the arm finds the cube in a camera image. To see how often that
works, let it try twenty tables:

```bash
ropaca test pick-cube --object "red cube" --trials 20
```

`ropaca logs` lists what has been run, and `ropaca replay` shows one of those runs again.

## Can your arm do it?

A skill says what it needs: how far to reach, how wide to open, how much to carry. For the reach, ropaca
doesn't trust one number from a data sheet. It works out from the arm's geometry whether the hand can get
to the whole working area at the right angle. If something doesn't fit, nothing moves and you see why.
This arm is too short:

```
pick-cube on Sketch test arm: NOT COMPATIBLE
  x  reach     can't work straight down beyond 28 cm (needs 30 cm)
  ok joints    5 (needs 5)
  ok gripper   opens 60 mm (needs 35 mm)
  ok payload   carries 100 g, estimated (needs 30 g)
  ok camera    front, 640x480 (needs 640x480)
```

## Write a skill once

```python
@skill
def pick_cube(ctx: Context, object: str, speed: float) -> Result:
    target = ctx.vision.find(object)
    if target is None:
        return ctx.fail("object_not_found", f"I can't see a {object}.")

    grasp = ctx.grasp.top_down(target)
    if not ctx.arm.can_reach(grasp):
        return ctx.fail("out_of_reach", f"The {object} is somewhere this arm can't pick it up.")

    ctx.gripper.open()
    ctx.arm.move_above(grasp, speed=speed)
    ctx.arm.move_to(grasp, speed=speed / 2)
    ctx.gripper.close()
    ctx.arm.lift(0.06, speed=speed)
    return ctx.check_success()
```

That is all its code. It has no pins, no motors and no joint angles, so nothing ties it to one arm. That
it really works on a second, different arm is [the next thing to prove](ROADMAP.md). [Write your first one](docs/write-a-skill.md).

## Does it work?

We publish the numbers, including the bad ones.

| Skill | Arm | Simulated | Real |
|---|---|---|---|
| pick-cube, red cube | SO-101 | 100 of 100 (100%, likely 96-100%) | not tried yet |
| pick-cube, green block | SO-101 | 100 of 100 (100%, likely 96-100%) | not tried yet |
| pick-cube, blue ball | SO-101 | 0 of 100 (0%, likely 0-4%) | not tried yet |

The skill isn't made for balls: they roll away as the gripper closes. All numbers, and the seeds to repeat
them, are in [results.json](docs/results.json).

Each number is a count, with the range that the true rate probably lies in. Every night, the same trials
run again. To repeat them yourself: `uv run scripts/measure.py`.

## What it can't do

- **Move a real arm.** That comes next. Success in simulation says little about a real arm.
- **Make every skill work on every arm.** Skills that use a neural network often need fine-tuning on a new
  arm.
- **Replace a power switch.** ropaca limits what an arm does, but it isn't a safety system.
  [Read this first](SAFETY.md).

## How it works

A **skill** says what it needs. A **profile** says what your arm has. ropaca brings the two together: it
finds things in the camera image, works out the joint angles, and checks every movement against your
arm's limits. The skill never talks to a motor.

[Architecture](docs/architecture.md) · [Units and frames](docs/conventions.md) ·
[Decisions](docs/decisions.md) · [Similar projects](docs/prior-art.md)

## ropaca and LeRobot

[LeRobot](https://github.com/huggingface/lerobot) collects data and trains neural networks for robots.
ropaca doesn't replace that. It packages skills, checks them against an arm and runs them, and later it
will run what you train with LeRobot too.

## Join in

- [Write a skill](docs/write-a-skill.md) and try it in simulation.
- Describe your own arm in one file, like [this one](tests/arms/sketch/profile.yaml), and simulate it
  with `--arm ./my-arm`.
- Tell us what goes wrong, or what you miss, in an [issue](https://github.com/rohitjg13/ropaca/issues).

Apache-2.0. The model of the SO-101 comes from The Robot Studio and MuJoCo Menagerie
([details](THIRD_PARTY.md)).
