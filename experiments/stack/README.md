# A network that corrects itself, and a second task

**The goal** was a second task for [the network that picks up a red cube with any arm that fits](../any-picture/README.md): putting it on a blue one. **Everything here is simulated and untested on hardware.**

## In short

- **The network now corrects its own mistakes near the cube, at least partly.** That made it better at picking up the cube: 736 of 800 scenes instead of 668. This version comes with ropaca as [`pick-red-cube`](../../skills/pick-red-cube/README.md).
- **It has learned a second task:** put the red cube into an area on the left, as [`put-red-cube`](../../skills/put-red-cube/README.md).
- **Stacking missed its target.** A third network put the red cube on the blue one in 363 of 800 scenes. On the four arms of the training that is 42 of 100 on average, and we had asked for 60. So it doesn't come with ropaca.
- On the way we found a mistake in ropaca itself, and one in our own tests.

## 1. How exact does stacking have to be?

A program put one cube on the other with four arms, 15 scenes each, and we moved its hand to the side on purpose:

| Beside by | 0 mm | 4 mm | 8 mm | 12 mm | 16 mm |
|---|---|---|---|---|---|
| While putting down, worked of 60 | 58 | 59 | 57 | 35 | 0 |
| While grasping, worked of 60 | 58 | 59 | 57 | 52 | 28 |

The network was beside the cube by 9 to 14 mm in the middle case, and by about 20 mm in 9 of 10. So it had to become more exact first.

## 2. Why it was beside the cube

With the hand in its right place, the network aims 4 to 6 mm beside the cube. But when we shifted the hand by 15 mm in the last second, its aim went along by 80 to 96% of that. It followed the hand instead of the cube.

There were two reasons. Close to the cube, the arm hides it completely. And in the examples, the hand was always on its right way, so the network had never seen a mistake.

Both can be changed without a new recording, because we know where the arm and all things stood in each example. So [redraw.py](../any-picture/redraw.py) makes the pictures again:

- **It remembers.** What the arm hides is shown as it was last seen.
- **The hand is often a little beside its way,** by up to 25 mm and 15 degrees when it is low. The answers stay the right ones.

## 3. Did it help?

The network of `pick-red-cube` 0.2.0 learned 20,000 steps more with these pictures. The rule was written down before: it helps if (1) its aim goes along by at most half of a shift, on the SO-101 and the WidowX 250 S, (2) it is better on the two weakest arms, by a sign test with p < 0.05, and (3) it loses at most 5 scenes on two others.

| 50 new scenes each | Before | After |
|---|---|---|
| SO-101 | 27 | 37 |
| Kinova Gen3 lite | 30 | 35 |
| Franka Panda | 36 | 44 |
| WidowX 250 S | 49 | 50 |

- (1) **No:** the SO-101 still went along by 59%. The WidowX, with 42%, was good enough.
- (2) Yes, but close: 30 scenes only worked after it, and 15 only before (p = 0.036).
- (3) Yes: 10 only after, and 1 only before.

So it had helped, but not enough for stacking, and an easier second task came first. [Part 7](#7-stacking) tells how stacking went after that.

**In ropaca itself,** with the same 100 scenes for each arm that version 0.2.0 had been tested with, and with the correction of part 5:

| Arm | In the training? | 0.2.0 | 0.3.0 |
|---|---|---|---|
| SO-101 | yes | 64 | 73 |
| ReactorX-200 | yes | 98 | 100 |
| WidowX 250 S | yes | 98 | 99 |
| Franka Panda | yes | 73 | 85 |
| ViperX 300 S | no | 97 | 100 |
| UFACTORY xArm 7 | no | 94 | 96 |
| Kinova Gen3 lite | no | 56 | 83 |
| ARX L5 | no | 88 | 100 |
| **all 800** | | **668** | **736** |

98 scenes only worked with the new version, and 30 only with the old one. We can't say how much of that comes from the network, from the memory or from the correction. For the SO-101 alone, it could still be chance (p = 0.16).

## 4. A second task

A program put the red cube into an area of 12 x 10 cm, 150 times with each of four arms. The pictures were made as in part 2, with mistakes also while the hand carries the cube. The network from part 3 then learned 40,000 steps.

The rule, written before: it works if it gets at least 75 of 100 on average on the four arms of the training and nowhere there less than 60, and also on new arms if it gets at least 60 on two of the three that nobody had touched for this task. The version was chosen with 40 other scenes for each of the four: 119, 141, 134 and 135 of 160 for the four versions, so it is the second.

| Arm | In the training? | Worked, of 100 |
|---|---|---|
| SO-101 | yes | 65 |
| ReactorX-200 | yes | 100 |
| WidowX 250 S | yes | 100 |
| Franka Panda | yes | 71 |
| ViperX 300 S | no | 100 |
| UFACTORY xArm 7 | no | 97 |
| ARX L5 | no | 97 |
| Kinova Gen3 lite | no, but we had tried movements on it | 80 |

**Yes, both.** On the SO-101 it mostly failed to grasp the cube: 29 times it never lifted it. On the Panda it often ran out of time: 17 times it was still holding the cube.

The numbers in the skill's own page come from another 800 scenes, in ropaca itself.

**The hand's place.** On the SO-101 only one finger moves, and pushes the cube by 12 mm to the other one. For the first network, the hand's place stayed where the cube had been. For putting something down, that is wrong. So here the place goes along with the cube, which a skill says with `follows: true`.

## 5. A mistake in ropaca

An arm hangs a little below where it is told to go, and ropaca corrects that while a network moves it. But it also took it for hanging that every motor is a little late while it moves. After a fast movement, the hand then stood up to 30 mm beside its place, for a few seconds.

With perfect movements played back, the Kinova's hand was 15.7 mm beside the cube before the correction and 3.6 mm after it (14 scenes). For the network of version 0.2.0 it isn't proven that this helps: in 80 scenes for each of three arms, 39 only worked with it and 26 only without it (p = 0.14).

## 6. A mistake in our test

The Kinova may only move half as fast as most others, so ropaca gives it twice the time. Our test of the experiment didn't, and at first showed 14 and 35 of 50 for part 3 instead of 30 and 35. We noticed because the same network had done much better before, and repeated all of those runs.

## 7. Stacking

**May it begin?** The network from part 4 had learned longer with the same kind of mistakes. Measured again, with 18 scenes for each arm, its aim went along with a shifted hand by 36% on the SO-101 and by 44% on the WidowX. The limit was still 50%, so stacking could begin.

**First, its eye had to see the blue cube as well.** We asked for at most 4 mm in the middle case, for both cubes, in scenes that it hadn't learned from:

| Attempt | Red | Blue |
|---|---|---|
| 6 rounds | 5.9 mm | 4.1 mm |
| 10 more | 4.1 mm | 3.2 mm |
| 10 more, in which red counts as much as blue | 3.7 mm | 3.1 mm |

By our rule, it would have ended after the second attempt. We made an exception and tried once more, because red had only had about 30% of the weight: it only counts until the hand closes. All three were measured with the same scenes, so the last numbers look a little better than they are.

**Then it learned** 60,000 steps from 150 examples with each of four arms. The rule, written before: it stacks if it gets at least 60 of 100 on average on the four arms of the training, and it also does so on new arms if it gets at least 50 on two of the three that nobody had touched for this task. The version was chosen with 40 other scenes for each of the four: 32, 77, 84, 67, 83 and 58 of 160 for the six versions, so it is the third. These 100 scenes for each arm are new:

| Arm | In the training? | Stacked, of 100 | Never lifted the red cube |
|---|---|---|---|
| SO-101 | yes | 13 | 77 |
| ReactorX-200 | yes | 60 | 1 |
| WidowX 250 S | yes | 64 | 1 |
| Franka Panda | yes | 31 | 10 |
| ViperX 300 S | no | 38 | 1 |
| UFACTORY xArm 7 | no | 62 | 2 |
| ARX L5 | no | 69 | 0 |
| Kinova Gen3 lite | no, but we had tried movements on it | 26 | 41 |

**It doesn't stack, by that rule:** 42 on average instead of 60. The part of the rule about new arms is met, with 62 and 69 on two of the three. So what it has learned isn't tied to the arms of the training. It just isn't good enough yet.

There are two reasons:

- **It isn't exact enough when it puts the cube down.** That is 304 of the 437 failures. In the middle case, the hand let go 14 mm beside the blue cube there, and 7 mm where it worked. That fits part 1, where 8 mm was fine and 12 mm often wasn't.
- **It doesn't get hold of the cube.** That is the other 133, and 118 of them were on the SO-101 and the Kinova. Both were also the weakest at picking up the cube, but there they managed 73 and 83. We don't know yet why it got so much worse.

The robot skill [`stack-cubes`](../../skills/stack-cubes/README.md), which is a program and no network, does much better: at least 37 of 40 on each of these arms. Those were other scenes.

## Do it yourself

It needs the environment with LeRobot 0.7.1, as [the first experiment](../any-picture/README.md#9-do-it-yourself).

```bash
python experiments/stack/scenes.py put SCENES --arms so101 rx200 wx250s panda --episodes 150
python experiments/stack/redraw.py put SCENES DATA
lerobot-train --policy.path=NETWORK --policy.pretrained_backbone_weights=null --policy.optimizer_lr=5e-5 \
  --policy.optimizer_lr_backbone=1e-5 --policy.push_to_hub=false --dataset.repo_id=local/put --dataset.root=DATA \
  --dataset.video_backend=pyav --output_dir=OUTPUT --seed=1 --steps=40000 --batch_size=8 --save_freq=10000
python experiments/stack/try_stack.py put so101 --model OUTPUT/checkpoints/020000/pretrained_model --trials 40 --seed 2100000 --save FILE
```

For stacking, it is `stack` instead of `put`, `eye.py` comes before the training, and the training has 60,000 steps.

All runs of parts 3, 4 and 7 are in [runs.jsonl](runs.jsonl).
