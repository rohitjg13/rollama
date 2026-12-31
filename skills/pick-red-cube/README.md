# pick-red-cube

Picks up a red cube, with one neural network for any arm that fits. Tested on eight so far, all simulated.

The network only knows the hand and not the arm, so nothing in it belongs to one kind of arm.

    ropaca run pick-red-cube --sim

It has no options. The first time, ropaca asks before it downloads LeRobot and PyTorch and then
[the network](https://huggingface.co/rohitjg/ropaca-pick-red-cube), which has 206 MB. It doesn't run on Windows yet.

**Needs:** at least 5 joints, a gripper with two fingers that opens 35 mm, and a front camera. The hand
must be able to point down at the table between 17 and 30 cm from the arm's base. `ropaca check pick-red-cube --arm NAME` says whether an arm fits.

On an arm that isn't in the table below, it may work or fail. Count it with `ropaca test pick-red-cube --arm NAME --sim`. It only moves a real arm of such a kind once it has worked in
at least half of 20 simulated trials there.

In simulation, it picked up the cube this often, in 100 new scenes for each arm:

| Arm | In the training? | Worked |
|---|---|---|
| SO-101 | yes | 89 |
| ReactorX-200 | yes | 100 |
| WidowX 250 S | yes | 99 |
| Franka Panda | yes | 85 |
| ViperX 300 S | no | 100 |
| UFACTORY xArm 7 | no | 96 |
| Kinova Gen3 lite | no | 88 |
| ARX L5 | no | 100 |

The network never learned on the last four, but we have corrected ropaca with the help of the last two, so they are no longer quite new to it.
This is its second version. It has also learned from examples in which the hand was a little beside its way, and remembers what the arm hides. In the same scenes, the first one
worked 668 times out of 800, and this one 736 times. After [a correction in ropaca itself](../../experiments/stack/README.md#8-another-mistake-in-ropaca), the same network works 757 times.
[The experiment](../../experiments/any-picture/README.md) says how it was made and what failed.
[`pick-cube`](../pick-cube/README.md) is a program for the same task. It works more often, and with other colours.

**Tested:** in simulation. Untested on hardware. The network has only ever seen simulated pictures, so expect it to fail on a real arm.
