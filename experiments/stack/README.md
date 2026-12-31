# A network that corrects itself, and a second task

**The goal** was a second task for [the network that picks up a red cube with any arm that fits](../any-picture/README.md): putting it on a blue one. **Everything here is simulated and untested on hardware.**

## In short

- **The network now corrects its own mistakes near the cube, at least partly.** That made it better at picking up the cube: 736 of 800 scenes instead of 668. This version comes with ropaca as [`pick-red-cube`](../../skills/pick-red-cube/README.md).
- **It has learned a second task:** put the red cube into an area on the left, as [`put-red-cube`](../../skills/put-red-cube/README.md).
- **Stacking missed its target, the second time only just.** A third network put the red cube on the blue one in 363 of 800 scenes, and in 459 of 800 others after we had corrected a mistake in ropaca. On the four arms of the training that is 42 and then 59 of 100 on average, and we had asked for 60. So it doesn't come with ropaca.
- On the way we found two mistakes in ropaca itself, and one in our own tests. [The second one](#8-another-mistake-in-ropaca) was why the SO-101 so often didn't get hold of the cube.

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

With the correction of part 8, the new version now gets 757. 98 scenes only worked with the new version, and 30 only with the old one. We can't say how much of that comes from the network, from the memory or from the correction. For the SO-101 alone, it could still be chance (p = 0.16).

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

The numbers in the skill's own page come from another 800 scenes, in ropaca itself and with the correction of part 8.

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
- **It doesn't get hold of the cube.** That is the other 133, and 118 of them were on the SO-101 and the Kinova. Both were also the weakest at picking up the cube, but there they managed 73 and 83. Part 8 says why.

The robot skill [`stack-cubes`](../../skills/stack-cubes/README.md), which is a program and no network, does much better: at least 37 of 40 on each of these arms. Those were other scenes.

## 8. Another mistake in ropaca

After the test of part 7 we looked at what the SO-101's hand did in its failures. In stacking, it hadn't lifted the cube in 13 of the 16 scenes in which it came down within 4 mm of it. So aiming wasn't the reason.

**It stood still.** The hand was in the right place and began to close, but it stopped while it was still 60% open. Then nothing moved any more until the time was up, although the network went on asking it to close. One finger of the SO-101 swings, and dips lower on its way. The network had put the hand 3 to 5 mm above the table, and ropaca's safety layer rightly didn't let the finger touch it. But it holds the whole arm then. So the network saw the same picture again, and asked for the same again.

ropaca's planner knows how low each hand can work, 5 to 8 mm depending on the arm, and all other robot skills keep to that. Only the way from a network to the arm didn't. Now it does.

**Did it help?** In 20 scenes with the network of part 7, the SO-101 stacked in 10 instead of 1. Then we repeated the official tests of both published skills, with the same networks and the same scenes. The rule, written before: it goes in if neither skill gets worse and no arm loses with p < 0.05.

| Arm | `pick-red-cube` before | now | `put-red-cube` before | now |
|---|---|---|---|---|
| SO-101 | 73 | 89 | 62 | 93 |
| ReactorX-200 | 100 | 100 | 99 | 99 |
| WidowX 250 S | 99 | 99 | 98 | 97 |
| Franka Panda | 85 | 85 | 68 | 65 |
| ViperX 300 S | 100 | 100 | 100 | 100 |
| UFACTORY xArm 7 | 96 | 96 | 97 | 95 |
| Kinova Gen3 lite | 83 | 88 | 78 | 89 |
| ARX L5 | 100 | 100 | 100 | 99 |
| **all 800** | **736** | **757** | **702** | **737** |

For `pick-red-cube`, 26 scenes only work now, and 5 only did before (p = 0.0002). For `put-red-cube` it is 47 and 12 (p < 0.0001).

**Stacking again,** once, with the same network, the same rule and 100 new scenes for each arm:

| Arm | In the training? | Part 7 | With the correction |
|---|---|---|---|
| SO-101 | yes | 13 | 53 |
| ReactorX-200 | yes | 60 | 67 |
| WidowX 250 S | yes | 64 | 67 |
| Franka Panda | yes | 31 | 48 |
| ViperX 300 S | no | 38 | 41 |
| UFACTORY xArm 7 | no | 62 | 67 |
| ARX L5 | no | 69 | 77 |
| Kinova Gen3 lite | no, but we had tried movements on it | 26 | 39 |
| **all 800** | | **363** | **459** |

**It misses the target again, by a little:** 58.75 on average on the arms of the training instead of 60. The part of the rule about new arms is met again. These are other scenes than in part 7, so luck is in the difference too. For the SO-101 it can't be luck (p < 0.0001). For the arms that gained less than 15, it could be.

What is left is mostly what part 7 says first: in 283 of the 341 failures, the arm lifted the red cube, but it didn't end up on the blue one.

**The Panda** is now the weakest arm. In 32 of its 35 failures with `put-red-cube`, ropaca held it back because two of its own links would have touched, and in 20 of the 65 scenes that worked. We haven't looked into that yet.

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

All runs of parts 3, 4 and 7 are in [runs.jsonl](runs.jsonl), and those with the stacking network of part 8.
