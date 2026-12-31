# Teach an arm with examples

Some robot skills are programs. Others are neural networks that have learned from examples: you move the arm, a camera
watches, and the network learns to do the same. This guide is about those. [LeRobot](https://github.com/huggingface/lerobot)
does the recording and the training, and ropaca prepares it, starts it and runs what comes out.

**Untested on hardware.** We have recorded with a simulated arm, and trained for a few steps, only to see that every
part works.

This guide is about networks that know the joints of one kind of arm, and so only run there. There is another way, in which a network
only knows the hand, and can try any arm that fits. In simulation, [one such network](../experiments/any-picture/README.md) picks up a cube with eight kinds of arm, and has learned with only four of them.
[Another](../experiments/stack/README.md) puts it into an area. They come with ropaca as [`pick-red-cube`](../skills/pick-red-cube/README.md) and [`put-red-cube`](../skills/put-red-cube/README.md), but the examples for them come from scripts, and not from `ropaca record`.

## What you need

- An arm that is [set up](../README.md#a-real-so-101), and a camera that `ropaca calibrate` knows. It needs
  `ropaca[camera]`.
- An SO-101 leader arm, or patience: the keyboard moves one joint at a time. Gamepads don't work yet.
- LeRobot and PyTorch. ropaca puts them into a folder of their own, says how large the download is, and asks first.
  On Linux, that needs Python 3.12 or 3.13: `uv tool install --python 3.13 ropaca`.
- For the training, a computer with a good GPU, or a lot of time.

## 1. Record

```bash
ropaca record "Pick up the red cube" --out cubes --leader PORT
```

`PORT` is where the leader arm is plugged in. Leave `--leader` out to use the keyboard. ropaca looks whether the
camera's picture is bright enough. Then it says what is about to happen, and a real arm only moves after you have typed
`go`. The terminal shows the keys for "this example is done", "do it again" and "end".

- Begin each example with the arm in its home pose, because `ropaca run` does that too. On the keyboard, `h` brings it
  there.
- Put things somewhere else each time, everywhere they may lie later. Don't move the camera between examples or
  afterwards. `ropaca record` doesn't notice that, and a network only knows what it saw from the old place.
- If the printed sheet from `ropaca calibrate` lies on the table, leave it there for the examples and afterwards. The network sees it too.
- `--speed 0.5` lets the arm follow faster than the usual quarter of its speed.
- LeRobot often begins with 50 examples. How many yours needs, nobody can say before.
- To record more on another day, run the same command again. It adds to the folder.

With `--sim`, you can practise all of it on a simulated arm. Its table is empty, so there is nothing to pick up.

**Nothing is uploaded.** LeRobot would do that by default, and to a public place. ropaca switches it off.

## 2. Train

You need a robot skill to begin with. It says how to tell whether it worked, and what lies on the table in simulation.
If it has weights, the training goes on from them. If not, or if they are for another number of joints, other cameras or
another rate, it begins from nothing, and ropaca says why. A folder with a `scene.py` as in
[every robot skill](write-a-skill.md) and this `skill.yaml` is enough:

```yaml
schema_version: 1
name: my-cube
version: 0.1.0
description: "Pick up the red cube, with a neural network"
license: Apache-2.0
kind: learned
sdk: ">=0.1,<0.2"
requires:
  min_joints: 5
  cameras: [{role: front}]
simulation: {supported: true, scene: scene.py}
success: {check: object_lifted, object: red cube, timeout_s: 30}
action: {space: joint, mode: absolute, rate_hz: 10, seconds: 15} # as long as your examples
model:
  runtime: lerobot
  policy: act
  weights: ./weights # it doesn't have to be there yet
  joint_units: degrees
  inputs:
    images: {front: observation.images.front}
    state: [shoulder_pan, shoulder_lift, elbow_flex, wrist_flex, wrist_roll, gripper]
  outputs:
    action: [shoulder_pan, shoulder_lift, elbow_flex, wrist_flex, wrist_roll, gripper]
trained_on: {arms: [so101], episodes: 1, simulated: false} # ropaca writes the new one
```

```bash
ropaca finetune ./my-cube --data cubes --out trained-cube
```

It shows LeRobot's command and asks before it runs it. You can also run it yourself. If the training is interrupted, the
same command goes on from the last checkpoint. There are five of them on the way.

**How long it takes** depends on your computer. We have measured it once: 2.1 to 2.4 steps a second on an Apple M3 with
10 GPU cores, with one camera. From nothing, ropaca suggests 100,000 steps, which would be half a day there. That number
is a guess, and `--steps` changes it.

**On a rented computer** it can be faster. `ropaca finetune ... --cloud` shows how, what an hour costs, and what gets
uploaded. ropaca never starts that itself. We haven't tried it.

## 3. Try it

```bash
ropaca test ./trained-cube --sim
ropaca run ./trained-cube
```

If your examples come from a real camera, expect the simulated test to fail. The network has never seen a simulated
picture. The other way round is the same, and more dangerous: a network that only knows simulated pictures will probably
fail on a real arm. ropaca reminds you of that before it moves.

The new robot skill only runs on the kind of arm that made the examples. For another arm, record again.
