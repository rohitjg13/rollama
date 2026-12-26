<h1 align="center">rollama</h1>
<p align="center"><b>Run any robot skill with one command.</b><br>
On the arm you bought, the arm you built, or no arm at all.</p>

**Early development.** The line above is the goal, not a description of today. So far rollama only runs
skills in a simulation, and the one arm that comes with it is made up, for its own tests. No real arm
works yet, and rollama isn't on PyPI.

## Try what exists

You need Linux or a Mac with Apple silicon, and [uv](https://docs.astral.sh/uv/), which installs Python
programs. Nobody has tried it on Windows. The first run downloads about 60 MB on a Mac and 100 MB on
Linux, and needs no account and no graphics card.

```bash
git clone https://github.com/rohitjg13/rollama.git
cd rollama
uv run --no-dev rollama run wave --arm ./tests/arms/sketch
```

A page opens in your browser, and a simulated arm waves at you there. Now ask whether the same arm could
pick up a cube:

```bash
uv run --no-dev rollama check pick-cube --arm ./tests/arms/sketch
```

(Where rollama itself tells you to type `rollama`, type `uv run --no-dev rollama`.) It can't, and you
see why before anything moves:

```
pick-cube on Sketch test arm: NOT COMPATIBLE
  x  reach     can't work straight down beyond 27 cm (needs 30 cm)
  ok joints    5 (needs 5)
  ok gripper   opens 60 mm (needs 35 mm)
  ok payload   carries 100 g, estimated (needs 30 g)
  ok camera    front, 640x480 (needs 640x480)
```

## The idea

A **skill** says what it needs: how far the arm must reach, how wide the gripper must open, which
camera. A **profile** says what your arm has. rollama compares the two before anything moves, works
out the joint angles, and checks every movement against your arm's limits.

The same skill should then run on arms its author has never seen, including homemade ones.

## Will it work with my arm?

Not yet, whichever arm you have. The first real one will be the SO-101, which has smart servos. After
that come homemade arms with ordinary hobby servos, driven by a small ESP32 board. Each arm is
described in one file, and [this example](tests/arms/sketch/profile.yaml) shows what goes in it.

## What comes first

1. A simulated arm that picks up a cube using camera images, with its success rate published.
2. The same skill, unchanged, on a second and very different arm. If that fails, the idea needs
   rethinking, and this page will say so.
3. Real arms.

## What it won't do

- **Make every skill work on every arm.** Skills that use a neural network often need fine-tuning on a
  new arm.
- **Replace a power switch.** rollama will limit what an arm does, but it isn't a safety system.
  [Read more](SAFETY.md).

## Read more

- [Write a skill](docs/write-a-skill.md), and try it in simulation
- [Architecture](docs/architecture.md), and the [conventions](docs/conventions.md) for units and frames
- [Prior art](docs/prior-art.md): similar projects, and what is different here

To hear about the first release, press *Watch* at the top of this page and choose *Releases*. Questions
and ideas are welcome as [issues](https://github.com/rohitjg13/rollama/issues).

Apache-2.0. Not affiliated with Ollama, or with the R package of the same name.
