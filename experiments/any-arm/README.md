# Can one trained network move different arms, also one it has never seen?

A learned robot skill predicts joint angles today, so ropaca refuses it on every other arm. Here the network never
sees a joint. It sees the picture and where the hand is, and says where the hand should go. ropaca turns that into
joint angles, and its safety layer checks them as always.

**Everything here is simulated and untested on hardware.** The design was written before any network was trained.

## What we expect

A network that learned on four different arms picks up the red cube with a fifth one, because all that
differs between the arms is on ropaca's side. What could break this: the new arm looks different, starts elsewhere and is slower.

## What goes in and out

| | |
|---|---|
| Picture | 320x240, front camera, 10 a second. Every arm gets the SO-101's camera and table |
| State | 6 numbers, measured |
| Action | the same 6 numbers, where the hand should be 0.1 s later. 20 at once, of which 10 are carried out |

1. `x`, `y`, `z`: the middle between the fingers, in metres, in the [base frame](../../docs/conventions.md). If only one finger
   moves (SO-101), this point is 24.5 mm from the fixed finger, where `pick-cube` wants the middle of a cube. ropaca knows which kind of hand it is.
2. `turn_cos`, `turn_sin`: the cosine and sine of four times the hand's turn about the vertical. A cube looks the same after a
   quarter turn, and each arm chooses the easiest of the four, so the network can't know which. ropaca takes the one nearest to where the
   hand is, and changes to another when the last joint is more than 60 degrees from home.
3. `gripper`: 0 is closed, 1 is open.

**No lean.** An arm with 5 joints can't take every angle at every place. So the network never hears of it: ropaca puts the hand at
the place first, then gives it the turn, then points it as straight down as this arm can. This only suits work from above. An arm with
joints to spare (the Panda) also drifts back towards its home posture, or it would fold up.

**Absolute, not relative.** Camera and base don't move, so a place in the picture is a place on the table, and an absolute target
doesn't let small mistakes add up, which was the trouble with our first joint network. The papers point the other way: UMI [3] and ZETA [5] (about
15 points better) use actions relative to the hand, but with a camera at the hand or cameras in many places. Second choice, from the same examples.

**Speed.** Arms differ in speed, and the network doesn't know by how much. Too fast an action is slowed down to what the arm may do.

**The look of the arm.** ropaca could paint the arm out of the picture, or one hand into it, as Mirage [1] does. That is worth trying
**second**: it needs a well calibrated camera on a real arm, and hides whether variety alone is enough. If the first network fails only on
the new arm, it is the next single change. Making up more looks, as in RoVi-Aug [2] and OXE-AugE [4], comes after that.

## Which arms

`pick-cube` fits five built-in arms. The Koch arm can't reach far enough.

| | Joints | Hand | Role |
|---|---|---|---|
| SO-101 | 5 | one finger swings, 71 mm | learns |
| ReactorX-200 | 5 | two slide, 56 mm | learns |
| WidowX 250 S | 6 | two slide, 54 mm | learns |
| Franka Panda | 7 | two slide, 80 mm | learns |
| **Kinova Gen3 lite** | 6 | two swing, 97 mm | **held out** |

The Gen3 lite has no relative among the others. Holding out the WidowX or the ReactorX would be too easy, as they share a maker and nearly a
hand. Holding out the SO-101 would leave no hand with one moving finger to learn from, and the Panda is the only one with 7 joints. So this asks
about a new arm *between* the known ones, and not about any arm at all. It is also the slowest, and the only one with blue fingers.

## What would mean yes or no

1. Choose the checkpoint with the four training arms only, 40 scenes each, seeds from 2,000,000. Never with the Gen3 lite.
2. Then run it once on the Gen3 lite and on each training arm, 100 scenes each, seeds from 3,000,000. Publish whatever comes out.

| Result | Meaning |
|---|---|
| The training arms average below 50 of 100 | **Nothing.** The network hasn't learned the task yet |
| Gen3 lite at least 50, and at least half of that average | **Yes**, for an arm like this one |
| Gen3 lite below 10 | **No**, not like this |
| In between | **Partly.** See how far beside the cube the hand comes down, then paint the arm |

A yes from one held-out arm is one case. Before anyone relies on it, hold out each of the others in turn.

To compare with:

- **The teacher**, played back through the same code (below). No network can do better by much.
- **Joint angles:** `pick-red-cube` on the SO-101. On the other four arms it can't run at all.
- **One arm only:** the same training with the SO-101's examples alone, run on the Gen3 lite. Without it, a yes doesn't show that the variety
  did it. It costs a second training, so only after a yes or a partly.

Seeds: `ropaca test` stays below 1,000,000. Examples begin at 1,000,000, and each arm has 100,000 of its own. The playback begins at 2,500,000.

## Can the interface do it at all?

Before any training: the places of the hand from the examples, played back at 10 a second and in 32 bits, through the same code as a network's
answers. Nothing corrects them on the way, as a network would. 20 scenes for each arm, seeds from 2,500,000, simulated.

| Arm | Worked |
|---|---|
| SO-101 | 19 of 20 |
| ReactorX-200 | 20 of 20 |
| WidowX 250 S | 20 of 20 |
| Franka Panda | 19 of 20 |
| **Gen3 lite, held out** | **20 of 20** |

Three more, in the same 20 scenes:

| | Worked |
|---|---|
| The SO-101's path, played back on the Gen3 lite | 14 of 20 |
| Gen3 lite, all places 10 mm wrong to one side | 20 of 20 |
| SO-101, all places 10 mm wrong to one side | 15 of 20 |

The first shows that a path of one hand means something to another. It also shows the limits: the Gen3 lite is slower and falls behind, and nobody waits
for it. A network looks again every second and can. The other two say how well a network has to aim: to about 1 cm.

The first try with the Panda failed: it folded up until it was in its own way. So it now drifts towards home (above). That was found with the
Panda and not with the arm that is held out.

**The pictures.** With its own camera, each arm sees the same cube at another place in the picture, because ropaca puts the camera where it suits the
arm's reach. With the SO-101's camera for all, a cube at the same place is at the same pixels for all five. The larger arms fill more
of the picture, and hide more of it.

## The examples

`make_examples.py` lets `pick-cube` do it, with the pushes off the path from `scripts/make_demonstrations.py`. 150 for each arm: 600 in all, 100 more than
`pick-red-cube` had, and no arm gets more examples than another. 57,269 pictures, 84 MB. The seeds of 5 runs that failed, all with the Panda, are left out.

| Arm | Pictures | Middle length | Longest |
|---|---|---|---|
| SO-101 | 14,589 | 8.7 s | 13.7 s |
| ReactorX-200 | 10,292 | 6.9 s | 7.5 s |
| WidowX 250 S | 12,224 | 8.1 s | 8.3 s |
| Franka Panda | 20,164 | 13.2 s | 29.9 s |

So a third of the pictures are the Panda's, which takes long ways around itself.

## The training

ACT, with the same picture size and the same 20 actions as `pick-red-cube`. So the two networks differ in their numbers and examples only,
`worker/policy.py` can run it as it is, and it trains on this Mac in a night. A diffusion policy copes better with several right answers, but thinks and
trains for longer, and the quarter turns have already taken away the main choice. LeRobot's large pretrained models are too much for 16 GB of memory.

**Don't use `scripts/train_pick_red_cube.sh` as it stands.** With its settings, the joint network only got to 4 of 40 after 30,000 steps. The likely cause:
LeRobot's ACT freezes a part of the eye (BatchNorm) and learns slowly (1e-5), which is made for an eye that can see already, and ours began with random numbers.
So first teach the eye, a ResNet-18, on these pictures where the cube is. Then begin the training with that eye, in `BEGIN`, and
with 1e-4 for the rest. The examples know the place of the cube: it is where the hand is (`x`, `y`) when the gripper begins to close. To judge the eye, keep back
examples of each arm, and not the last ones, which are all the Panda's.

In the environment with LeRobot 0.7.1, with absolute paths:

```bash
python experiments/any-arm/make_examples.py DATA --arms so101 rx200 wx250s panda

HF_HUB_OFFLINE=1 lerobot-train \
  --dataset.repo_id=local/any-arm --dataset.root=DATA --dataset.video_backend=pyav \
  --policy.path=BEGIN --policy.pretrained_backbone_weights=null \
  --policy.optimizer_lr=1e-4 --policy.optimizer_lr_backbone=1e-5 \
  --policy.push_to_hub=false --save_checkpoint_to_hub=false --trackio.enable=false \
  --output_dir=OUTPUT --seed=1 --steps=100000 --batch_size=8 \
  --save_freq=10000 --log_freq=500 --num_workers=2
```

`BEGIN` is a policy folder with ACT's settings (20 actions, 10 of them carried out), the scales of these examples and the eye. The switches for the Hub and Trackio keep
everything on this computer. That this command starts was tried for 3 steps on the processor, with an eye that couldn't see yet.

Then, for each training arm, and only at the end for `gen3lite`:

```bash
python experiments/any-arm/try_policy.py so101 --model OUTPUT/checkpoints/030000/pretrained_model --trials 40 --seed 2000000
```

## If it works, what has to change in ropaca

- **Manifest.** `action` has `space: ee`, `mode: absolute` and `frame: base` already. New: a `rotation` that is only the turn, after how many degrees
  a turn looks the same again (90 for a cube), and that the point is the middle between the fingers. New as well: where the front camera
  stands in the base frame, and `tested_on`, a list of arms with trials and successes.
- **Matcher.** Three answers. Learned on this arm: as today. Never learned on it, but in `tested_on`: it may run, with the number from that test beside
  it, and "simulated". Neither: **not compatible**, "nobody has tried this network on this arm", however well its hand fits. The `check` also
  compares the camera's place with the one from the training.
- **Adapter.** What `Hand` does here, for the state and for the actions. `Session._act`, the worker and the safety layer stay as they are.
- **Simulation.** One camera place for every arm. Today each arm gets a camera that suits its own reach, so the same cube is
  elsewhere in the picture.

## The step after this one: a camera that stands somewhere else

Not built and not tested. One change at a time: first another arm, then another camera.

ropaca measures where a real camera stands (`ropaca calibrate`). The network's numbers are in the base frame, so another camera changes only the
picture. Two things that go together:

1. **Turn the picture into the one from the training's place.** Lens, place and direction of both cameras are known. So for every pixel of the picture that the
   network expects, ropaca can work out which point of the table it shows, and where the real camera sees that point. For what is flat on the
   table, this is exact, as far as the calibration is. **Tall things aren't:** they lean away from the camera. If the real camera looks down at 40 degrees and
   not at 50, the top of a 25 mm cube lands 9 mm beside its place, and the arm is bent a lot. What the real camera
   can't see stays empty. So this suits a camera that stands a bit differently, and not one on the other side of the table.
2. **Move the camera a little in the examples,** at random for each one, and turn the pictures back in the same way. Then the network has
   seen leaning cubes, bent arms and empty edges, and learns that only the foot of a cube says where it is. It also covers mistakes in the
   calibration. RoVi-Aug [2] does something like it with made-up camera angles. How far to move it has to be tried, from about 2 cm and 2 degrees upwards.

Nobody has to make the examples a second time. `scenes/ARM-SEED.npz` beside the dataset has the arm, the seed, the objects and how everything
stood in each picture. `hand.on_stage` with these builds the same scene, `qpos` puts everything in its place, and any camera can look.

## Papers

1. Mirage, <https://arxiv.org/abs/2402.19249>: hand actions, and the known arm painted over the new one.
2. RoVi-Aug, <https://arxiv.org/abs/2409.03403>: made-up robots and camera angles in the training pictures.
3. UMI, <https://arxiv.org/abs/2402.10329>: actions relative to the hand, for any arm.
4. OXE-AugE, <https://arxiv.org/abs/2512.13100>: more kinds of arms in the examples help on unseen ones.
5. ZETA, <https://arxiv.org/abs/2609.02546>: hand actions about 15 points better, more kinds of arms about 18. It also asks to say whether the
   new arm was in any training data. Here it is in none.

We read their summaries on arXiv, not every detail.
