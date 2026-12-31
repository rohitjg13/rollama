<p align="center"><img src="docs/assets/logo.svg" width="88" alt=""></p>
<h1 align="center">ropaca</h1>
<p align="center"><b>Run any robot skill with one command.</b><br>
On the arm you bought, the arm you built, or no arm at all.</p>

<p align="center"><img src="docs/assets/hero.gif" width="960"
alt="The same command is typed for two very different simulated robot arms, and both pick up a red cube"></p>

```bash
uvx ropaca demo
```

No robot, no GPU, no account. A simulated arm starts moving on your laptop. You need
[uv](https://docs.astral.sh/uv/) and Linux or a Mac with Apple silicon. On Windows, ropaca
can only simulate. An automatic test tries that on GitHub's computers, but no person has used it there yet.

**So far, "no arm at all" is the only one of the three that has been tried.** What ropaca needs for a real
SO-101 or a [homemade arm](#a-homemade-arm) is written, but untested on hardware.

## Run a robot skill

```bash
uv tool install ropaca
ropaca run pick-cube --object "red cube"
```

This opens a page in your browser where you can watch. The table looks different every time, and the arm finds the cube in a camera image. To see how often that
works, let it try twenty tables:

```bash
ropaca test pick-cube --object "red cube" --trials 20
```

`ropaca logs` lists what has been run, and `ropaca replay` shows one of those runs again. `ropaca control`
lets you move the arm yourself, with the keyboard. `ropaca show` says what a robot skill needs.

Without `--arm`, you get a simulated SO-101. These simulated arms are built in:

| `--arm` | Arm | Joints | Gripper |
|---|---|---|---|
| `so101` | SO-101 | 5 | One finger swings towards the other |
| `wx250s` | WidowX 250 S | 6 | Two fingers slide |
| `panda` | Franka Panda | 7 | Two fingers slide |
| `gen3lite` | Kinova Gen3 lite | 6 | Two fingers swing, with two joints each |
| `rx200` | ReactorX-200 | 5 | Two fingers slide |
| `koch` | Koch low-cost arm | 5 | One finger swings towards the other |
| `xarm7` | UFACTORY xArm 7 | 7 | Two fingers swing, and stay parallel |
| `vx300s` | ViperX 300 S | 6 | Two fingers slide |
| `arx-l5` | ARX L5 | 6 | Two fingers slide |

**This page is a little ahead of the released version, 0.7.0.** [The changelog](CHANGELOG.md) says what isn't released yet.

These robot skills are built in. `ropaca run NAME --help` shows their options.

| Robot skill | What the arm does |
|---|---|
| [`wave`](skills/wave/README.md) | Raises its hand and waves. The first one to try on a new arm |
| [`dance`](skills/dance/README.md) | Dances to a beat, as fast as you say |
| [`pick-cube`](skills/pick-cube/README.md) | Picks up a cube of the colour that you name |
| [`stack-cubes`](skills/stack-cubes/README.md) | Puts one cube on top of another |
| [`sort-by-colour`](skills/sort-by-colour/README.md) | Puts the cubes of one colour on the left, and those of another on the right |
| [`press-button`](skills/press-button/README.md) | Presses the button that you name, once, and no other |
| [`draw-shape`](skills/draw-shape/README.md) | Draws a star, a heart, a house or another shape with a pen |
| [`tic-tac-toe`](skills/tic-tac-toe/README.md) | Plays with three cubes for each side, and moves both |
| [`pick-red-cube`](skills/pick-red-cube/README.md) | Picks up a red cube, with a neural network for any arm that fits |
| [`put-red-cube`](skills/put-red-cube/README.md) | Puts a red cube into an area on the left, with a neural network too |

## One neural network for any arm that fits

**Tested on eight so far, all simulated.**

<p align="center"><img src="docs/assets/network.gif" width="960"
alt="Eight different simulated robot arms pick up the same red cube at the same time. Four of them are marked as never seen by the network"></p>

```bash
ropaca run pick-red-cube --arm vx300s --sim
ropaca run put-red-cube --arm vx300s --sim
```

A neural network that has learned with one arm usually fails with another. Ours never see an arm: ropaca hides it in the camera's picture and draws the
same simple hand instead. The network says where that hand should go, and ropaca works out the joints. Both learned with four of these arms, and work with
all eight.

- **Try it on yours.** It needs at least 5 joints, two fingers that open 35 mm, and a hand that can point straight down 17 to 30 cm from the arm's base.
  `ropaca check` says whether your arm fits. Even then it may fail: two of the four new arms only did well after we had corrected something in ropaca.
- **A real arm has to wait.** If the network didn't learn on that kind of arm, it first has to work in at least half of 20 simulated trials there.
- **They don't always work.** Depending on the arm, `pick-red-cube` got the cube in 73 to 100 of 100 new scenes, and `put-red-cube` put it into its area
  in 62 to 100 of 100 scenes. The clip shows a scene that all eight managed.
- **Each does one thing, and all of it is simulated.** The programs `pick-cube` and `sort-by-colour` do the same more often. How we made the networks, and what
  failed: [the first one](experiments/any-picture/README.md), and [the better one and the second task](experiments/stack/README.md).
- **The first time, it asks before it downloads** LeRobot and PyTorch (about 250 MB on a Mac, 400 MB on Linux) and the network (206 MB each). They don't run on Windows yet.

## Can your arm do it?

A robot skill says what it needs: how far to reach, how wide to open, how much to carry. For the reach, ropaca
doesn't trust one number from a data sheet. It works out from the arm's geometry whether the hand can get
to the whole working area at the right angle. If something doesn't fit, nothing moves and you see why.
The smallest of the arms above is too short for this one:

```
pick-cube on Koch low-cost arm: NOT COMPATIBLE
  x  reach     can't work straight down beyond 23 cm (needs 30 cm)
  ok joints    5 (needs 5)
  ok gripper   opens 49 mm (needs 35 mm)
  ok payload   carries 50 g, estimated (needs 30 g)
  ok camera    front, 640x480 (needs 640x480)
```

## A real SO-101

**Untested on hardware.** All of this passes its tests on a fake arm that we wrote from the maker's documents,
and nobody has tried it on a real one. If you want to be the first, begin with the
[checklist](docs/hardware-checklist-so101.md), which goes in small steps, and with [SAFETY.md](SAFETY.md).

```bash
uv tool install "ropaca[camera]"
ropaca setup       # you move the arm by hand, and ropaca learns its joints
ropaca control     # move it with the keyboard
ropaca calibrate   # find out where the camera stands, with a printed sheet
ropaca run pick-cube --object "red cube"
ropaca stop        # from any other terminal
```

**Once an arm is set up, `run` and `test` move it**, and only `--sim` goes back to the simulation. Nothing moves
before you have typed `go`, unless a robot skill has already proved itself in twenty real trials.

## A homemade arm

**Untested on hardware.** For an arm with 4 to 6 joints, a gripper, hobby servos and an ESP32 board. You need no model of it and
no programming. Begin with [how to add your arm](docs/add-your-arm.md) and [how to wire it](docs/wiring.md), best before you screw it
together, and go through the [checklist](docs/hardware-checklist-homemade.md) the first time. These are the commands in it:

```bash
uv tool install "ropaca[camera,flash]"
ropaca flash                  # puts our program on the board
ropaca setup --arm homemade   # you turn each joint with the arrow keys, and ropaca draws the arm
ropaca list                   # what can it do?
```

## Write a robot skill once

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

That is all its code. It has no pins, no motors and no joint angles, so nothing ties it to one arm. In
simulation, this same file works on eight arms with five, six and seven joints. We kept two of them for the end,
without a change to ropaca. One worked at the first attempt, and the other
[showed a fault in our simulation](docs/decisions.md).

Robot skills can also put things down, stack, push, press buttons and draw. To make your own, start with one that
already runs:

```bash
ropaca skill new my-skill
```

[Your first one in 10 minutes](docs/first-skill.md) · [All that a robot skill can do](docs/write-a-skill.md) ·
[The fields of skill.yaml](docs/skill-yaml.md) · [Neural networks: record examples and train](docs/learned-skills.md)

## Robot skills by others

This part is new, and **the public list is still empty**. `ropaca search` finds robot skills that others share, and `ropaca pull priya/fold-towel` installs one. `ropaca update` and `ropaca rm` do what they say. The name always
begins with the author's name on GitHub.

Such a skill is a program by someone you may not know, and **it can do everything that you can do on your computer**. So
ropaca shows who made it and where its code is, and asks before it installs anything. It checks that you get exactly the files
that are in the list, and refuses versions that turned out to do harm. It can't tell you whether a program is safe.
[Share your own](docs/share-a-skill.md) · [More about the list](registry/README.md)

## Does it work?

We publish the numbers, including the bad ones. **All of them are from simulations. Nobody has tried a real arm yet.**

| Robot skill | SO-101 | WidowX 250 S | ReactorX-200 | Franka Panda | Kinova Gen3 lite | UFACTORY xArm 7 | ViperX 300 S | ARX L5 |
|---|---|---|---|---|---|---|---|---|
| pick-cube, red cube | 100 of 100 | 100 of 100 | 100 of 100 | 98 of 100 | 100 of 100 | 100 of 100 | 100 of 100 | 100 of 100 |
| pick-cube, green block | 100 of 100 |  |  |  |  |  |  |  |
| pick-cube, blue ball | 0 of 100 |  |  |  |  |  |  |  |
| stack-cubes, red cube, blue cube | 40 of 40 | 40 of 40 | 40 of 40 | 37 of 40 | 39 of 40 | 40 of 40 | 40 of 40 | 38 of 40 |
| press-button, red button | 100 of 100 | 40 of 40 | 40 of 40 | 37 of 37 | 40 of 40 | 40 of 40 | 37 of 40 | 40 of 40 |
| sort-by-colour, red cube, blue cube | 38 of 40 | 40 of 40 | 40 of 40 | 40 of 40 | 40 of 40 | 40 of 40 | 40 of 40 | 39 of 40 |
| draw-shape, star | 40 of 40 | 20 of 20 | 20 of 20 | 20 of 20 | 20 of 20 | 20 of 20 | 0 of 20 | 20 of 20 |
| tic-tac-toe, red cube, blue cube | 39 of 40 | 40 of 40 | 40 of 40 | 38 of 40 | 39 of 40 | 37 of 40 | 40 of 40 | 40 of 40 |
| pick-red-cube | 73 of 100 | 99 of 100 | 100 of 100 | 85 of 100 | 83 of 100 | 96 of 100 | 100 of 100 | 100 of 100 |
| put-red-cube | 62 of 100 | 98 of 100 | 99 of 100 | 68 of 100 | 78 of 100 | 97 of 100 | 100 of 100 | 100 of 100 |

Each number is a count of new, random scenes. Few of them say little: 38 of 40 means that the true rate is probably 83-99%. An empty field means that
we haven't measured it. All arms run the same file, unchanged.

- `pick-cube` isn't made for balls: they roll away as the gripper closes.
- The simulated ViperX sticks in its elbow while it draws. So its pen is 3.1 mm beside the star, and 3 are allowed.

The seeds to repeat them are in [results.json](docs/results.json). Every night, the same trials run again, except those of the neural networks, which would take
too long there. To repeat them yourself: `uv run scripts/measure.py`.

## What it can't do

- **Promise anything about a real arm.** Nobody has tried it on one yet, and success in simulation says little
  about that.
- **Make every robot skill work on every arm.** Most that use a neural network need fine-tuning on a
  new arm. [The ones above](#one-neural-network-for-any-arm-that-fits) don't, but nobody can say beforehand how well they do there.
- **Replace a power switch.** ropaca limits what an arm does, but it isn't a safety system.
  [Read this first](SAFETY.md).

## If something doesn't work

`ropaca doctor` looks at your computer and your arm. [This page](docs/troubleshooting.md) has the usual problems, and what helps.

## How it works

A **robot skill** says what it needs. A **profile** says what your arm has. ropaca brings the two together: it
finds things in the camera image, works out the joint angles, and checks every movement against your
arm's limits. The robot skill never talks to a motor.

[Architecture](docs/architecture.md) · [Units and frames](docs/conventions.md) ·
[Decisions](docs/decisions.md) · [Similar projects](docs/prior-art.md)

## ropaca and LeRobot

[LeRobot](https://github.com/huggingface/lerobot) collects data and trains neural networks for robots.
ropaca doesn't replace that. It packages robot skills, checks them against an arm and runs them, also those that
[you train with LeRobot](docs/learned-skills.md). With [a plugin](lerobot_robot_ropaca/README.md), LeRobot's own programs
can move a ropaca arm. It is untested on hardware.

## Join in

- [Write a robot skill](docs/first-skill.md) and try it in simulation.
- [Add your arm](docs/add-your-arm.md), and share its description with others who have built the same one.
- Tell us what goes wrong, or what you miss, in an [issue](https://github.com/rohitjg13/ropaca/issues).
- [Help with ropaca itself](CONTRIBUTING.md). A test on a real arm helps most.

Apache-2.0. The models of the arms come from The Robot Studio, Trossen Robotics, Franka Robotics, Kinova,
Alexander Koch, UFACTORY, ARX and MuJoCo Menagerie, under their own licences ([details](THIRD_PARTY.md)).
