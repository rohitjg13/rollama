# put-red-cube

Picks up a red cube and puts it into an area on the left, with one neural network for any arm that fits. Tested on eight so far, all simulated.

The network only knows the hand and not the arm, so nothing in it belongs to one kind of arm.

    ropaca run put-red-cube --sim

It has no options. The first time, ropaca asks before it downloads LeRobot and PyTorch and then
[the network](https://huggingface.co/rohitjg/ropaca-put-red-cube), which has 206 MB. It doesn't run on Windows yet.

**Needs:** at least 5 joints, a gripper with two fingers that opens 35 mm, and a front camera. The hand
must be able to point down at the table between 17 and 30 cm from the arm's base. `ropaca check put-red-cube --arm NAME` says whether an arm fits.

**The area** is 12 x 10 cm: 16 to 28 cm in front of the arm, and 6 to 16 cm to the left. It has to be empty. The network has learned this one place, so it can't put the cube anywhere else.

On an arm that isn't in the table below, it may work or fail. Count it with `ropaca test put-red-cube --arm NAME --sim`. It only moves a real arm of such a kind once it has worked in
at least half of 20 simulated trials there.

In simulation, the cube ended completely in the area this often, in 100 new scenes for each arm:

| Arm | In the training? | Worked |
|---|---|---|
| SO-101 | yes | 93 |
| ReactorX-200 | yes | 99 |
| WidowX 250 S | yes | 97 |
| Franka Panda | yes | 65 |
| ViperX 300 S | no | 100 |
| UFACTORY xArm 7 | no | 95 |
| Kinova Gen3 lite | no | 89 |
| ARX L5 | no | 99 |

[The experiment](../../experiments/stack/README.md) says how it was made and what failed. In 32 of the 63 failures, the arm still touched the cube at the end, and 23 of those were with the Panda.
[`sort-by-colour`](../sort-by-colour/README.md) is a program for a similar task, and works more often.

**Tested:** in simulation. Untested on hardware. The network has only ever seen simulated pictures, so expect it to fail on a real arm.
