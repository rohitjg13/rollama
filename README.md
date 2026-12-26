<h1 align="center">rollama</h1>
<p align="center"><b>Run any robot skill with one command.</b><br>
On the arm you bought, the arm you built, or no arm at all.</p>

**Early development.** The line above is the goal, not a description of today. So far the only thing
you can do is print the version. There is early simulator code, but no command uses it yet, and
rollama isn't on PyPI.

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

## Read more

- [Architecture](docs/architecture.md), and the [conventions](docs/conventions.md) for units and frames
- [Prior art](docs/prior-art.md): similar projects, and what is different here

## Run what exists

You need Linux or a Mac with Apple silicon, and [uv](https://docs.astral.sh/uv/), which installs Python
programs. Nobody has tried it on Windows. The first run downloads about 80 MB, most of it a simulator,
and then prints the version.

```bash
git clone https://github.com/rohitjg13/rollama.git
cd rollama
uv run --no-dev rollama --version
```

To hear about the first release, press *Watch* at the top of this page and choose *Releases*. Questions
and ideas are welcome as [issues](https://github.com/rohitjg13/rollama/issues).

Apache-2.0. Not affiliated with Ollama, or with the R package of the same name.
