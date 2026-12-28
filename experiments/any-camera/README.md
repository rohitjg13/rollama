# Can a trained network keep working when the camera stands somewhere else?

A learned robot skill only knows the pictures from its training. If the camera stands elsewhere, the cube is elsewhere in the picture, and
the arm goes to the wrong place. But ropaca calibrates each camera. So it can turn the present picture into the one that the training's camera would have
seen, and the network never notices. That needs no new training.

**Everything here is simulated and untested on hardware.** This page up to "What would mean yes or no" was written before anything was measured.

## The maths

A pixel shows the first thing on a straight line from the camera. If everything were flat and we knew the plane, each pixel of the training's picture would show
one known point, and we could look up where the present camera sees that point. So, for every pixel of the picture that the network expects:

1. Through the training's lens, backwards: from the pixel to a direction, and from there to the base frame.
2. Along this direction to the plane `z = height`: one point in space.
3. Through the present lens, forwards: from the point to a place in the present picture. Mix the four pixels around it.

For lenses that bend nothing, this is a homography. For real ones, steps 1 and 3 also take the bending out and put it in. So the result looks as if it came from the
training's lens, with its faults.

**What is exact, and what isn't.** All that lies in the plane is exact, as far as the calibration is. If the camera only turns and doesn't move, everything is exact, at any
height. If it moves by `d` and is `H` above the table, something `h` above the plane lands about `d * h / (H - h)` beside its place on the table. The simulated
camera of the SO-101 is 57 cm above the table and 74 cm from the middle of it. So for a move of 10 cm we expect about 1 mm for something 5 mm above the plane, 2 cm for a hand that
is 10 cm above it, and more for the elbow.

**Which plane.** Not the table, but **half a cube above it: 12.5 mm.** The middle of the cube that the camera sees is near this height, and so are the fingertips when they close. On the table, only
shadows and edges would be exact, and nobody grips those. Both are measured. The network only gets the higher one.

**What the camera doesn't see.** The nearest pixel at the edge is repeated. The table is plain, so this looks like more table. Black corners would be something that the
network has never seen. But a cube that is out of sight stays out of sight, and nothing in the picture says so. So ropaca has to refuse if the camera doesn't
see all of the region where the skill works. What the arm hides from the new place is lost too.

**What this can't do.** It paints no new sides: a cube seen from the left still shows its left side. It suits a camera that stands a bit differently, and not one on the other side of
the table. A camera on the hand needs something else.

## Where it would sit in ropaca

`Session._act` takes a picture and shares it with the worker. Between the two it would call one function, `View` in and `View` out. The worker, the model and the safety layer stay as they are.
The skill's manifest needs what `calibration.yaml` already has for each camera: the size of the picture, the lens and the place in the base frame, now for the camera in
the training. It would go into `trained_on`, beside `reference_images`. This says nothing about pins, motors or boards, and nothing about the user's arm. Without it, all is as today.

## How we measure

The camera moves by 2, 5, 10, 20 and 30 cm. It stays aimed at the same point of the table, as somebody would do who puts a tripod elsewhere. Then it only turns, by 2, 5 and 10
degrees. The simulated camera's own errors stay on (noise, 1 mm and 0.15 degrees for each axis).

1. **Without a network.** Scenes from `pick-cube` on the SO-101, at four moments: at home, above the cube, at the grasp, with the cube up. The camera goes left, right, up, down, nearer and further.
   How far are the visible middle of the red cube and the point between the fingertips from where a real camera in the training's place has them? In pixels of a picture that is 640 wide, where
   1 pixel is 1.3 mm of table.
2. **The network's answers.** The same pictures, given to the network: real ones from the training's place, and corrected ones. How far apart does it send the hand? This doesn't need a run for each
   answer, so it can tell small differences apart.
3. **The network at work.** The same 40 scenes for each case, seeds from 2,000,000, with the camera moved in a direction that is random for each scene, and the same for all distances. With and without the correction.
4. **Worse calibration.** Step 1 again with 5 mm and with 1 degree.

## What would mean yes or no

Step 1, for one distance: **good** if in 9 of 10 pictures the cube is at most 4 pixels (5 mm) off, and the fingertips at the grasp at most 8 (10 mm). An SO-101 whose places were all 10 mm wrong still
picked up 15 of 20 cubes, and 19 without that ([any-arm](https://github.com/rohitjg13/ropaca/tree/main/experiments)).

Step 3, against the same network with its camera in the usual place, in the same scenes:

| Result | Meaning |
|---|---|
| Fewer than 10 of 40 in the usual place | **Nothing.** This network is too weak to show it |
| Corrected at 10 cm at least two thirds of the usual number, and uncorrected less than one third | **Yes**, for a camera that stands up to 10 cm away. The same for 20 and 30 cm |
| That only at 2 or 5 cm | **Partly.** Enough for a camera that somebody has bumped into, but not for "anywhere" |
| Corrected at 5 cm less than one third | **No**, not without new training |
| Corrected in the usual place less than two thirds | The correction itself does harm. Look for the mistake first |

Forty scenes are few. 12 of 40 means anything from 18 to 45%, so 12 and 8 can't be told apart. That is why step 3 also says how far beside the cube the hand comes down.

What we expect: the cube is right nearly everywhere, and the arm isn't. The network also hears the arm's joint angles, so it may not need to see the arm. Whether it does is the open question.

---

*All below was written after the design above, which hasn't been changed since.*

## In short

- **A camera that only points elsewhere: solved.** Turned by 5 degrees, the network picks up 11 of 40 with the correction and 0 of 40 without. In its usual place it is 12.
- **A camera that stands 10 to 30 cm elsewhere: not solved.** 10 of 120 with the correction and 6 of 120 without, where the usual place would have given about 36.
- **That loss comes from the arm in the picture, and not from the cube.** With the arm as a real camera would have seen it, it is 40 of 120 again, even after 30 cm. That is a trick of the simulation. But ropaca knows how the
  arm stands and what it looks like, so it could put the arm right by itself. That is the next step, and it isn't built.

## Results without a network

![What the camera sees, the corrected picture, and a real one from the training's place](pictures.jpg)

Left: what the camera sees. Middle: the corrected picture. Right: a real one from the training's place. The camera has moved, from top to bottom: 10 cm to its right; 10 cm back and turned by 10 degrees;
30 cm to the front; 30 cm up. The cubes and the shadows are where they should be. The arm leans.

20 scenes, four moments, six directions, the simulated camera's own errors. In pixels of 640, each 1.3 mm of table: the middle value, and what 9 of 10 stay below.

| Moved | Cube, not corrected | **Cube, corrected** | Cube, corrected for the table's plane | Fingertips at the grasp, corrected | 4.5 cm above it | At home | Part of the picture that isn't seen |
|---|---|---|---|---|---|---|---|
| not at all | 0.0 / 0.0 | **2.5 / 3.8** | 2.6 / 3.8 | 2.6 / 3.8 | 2.6 / 3.9 | 2.6 / 3.8 | 1% |
| 2 cm | 1.9 / 3.8 | **2.6 / 3.9** | 2.6 / 3.8 | 2.5 / 3.9 | 2.5 / 4.1 | 3.5 / 6.0 | 2% |
| 5 cm | 4.7 / 9.6 | **2.6 / 3.9** | 2.6 / 4.1 | 2.6 / 3.8 | 3.1 / 5.2 | 7.4 / 11.2 | 5% |
| 10 cm | 9.9 / 18.9 | **2.7 / 4.1** | 2.8 / 4.6 | 2.6 / 3.9 | 4.2 / 7.8 | 15.5 / 21.3 | 9% |
| 20 cm | 18.8 / 38.9 | **2.8 / 4.5** | 3.5 / 6.3 | 2.7 / 4.2 | 8.6 / 14.3 | 29.4 / 51.5 | 15% |
| 30 cm | 27.4 / 57.3 | **2.9 / 5.3** | 4.6 / 8.9 | 2.8 / 5.5 | 11.8 / 26.8 | 42.1 / 120.3 | 19% |
| turned by 2 degrees | 20.3 / 20.8 | **2.6 / 3.9** | 2.6 / 3.9 | 2.6 / 3.8 | 2.6 / 3.9 | 2.6 / 3.8 | 4% |
| turned by 5 degrees | 50.7 / 51.9 | **2.5 / 3.9** | 2.5 / 3.9 | 2.6 / 3.8 | 2.6 / 3.9 | 2.6 / 3.8 | 9% |
| turned by 10 degrees | 101.6 / 105.1 | **2.6 / 3.9** | 2.6 / 3.9 | 2.6 / 3.8 | 2.6 / 3.9 | 2.6 / 3.8 | 18% |

- **The cube stays within about 5 pixels (7 mm) up to 30 cm,** and most of that is the calibration and not the move: with the camera in its place, the correction alone already costs 3.8.
- **By the rule above, 5 cm and every turn are good, and 10 cm just isn't:** 4.1 pixels, where 4 was the limit. 20 and 30 cm miss it by more. The fingertips at the grasp are good everywhere.
- **The plane half a cube up is better than the table's** from 10 cm on.
- **A turn does far more harm than a move,** if nobody corrects it. 2 degrees shift the picture as much as 20 cm do when the camera is aimed at the same point again. Nobody aims a tripod that well by hand.
- **The arm is wrong as soon as it is high.** At home, after a move of 10 cm, the fingertips are 15 pixels off, and after 30 cm 42 (up to 120 and more).

### How exact must the calibration be?

The same with other mistakes in what ropaca believes about its camera. The way of the mistake is random for each scene. 20 scenes, the corrected cube, in pixels as above:

| Moved | No mistake at all | Usual (1 mm and 0.15 degrees for each axis) | 5 mm | 1 degree |
|---|---|---|---|---|
| not at all | 0.0 / 0.0 | 2.5 / 3.8 | 3.3 / 3.9 | 8.5 / 10.2 |
| 5 cm | 0.1 / 0.7 | 2.6 / 3.9 | 3.2 / 3.9 | 8.6 / 10.5 |
| 10 cm | 0.1 / 1.4 | 2.7 / 4.1 | 3.2 / 4.2 | 8.4 / 10.9 |
| 30 cm | 0.5 / 2.8 | 2.9 / 5.3 | 3.4 / 5.7 | 9.3 / 13.6 |

- With a perfect calibration, the cube would be within 3 pixels (4 mm) in 9 of 10 pictures, even after 30 cm. The rest is the calibration's.
- **The direction counts, and not the place.** 5 mm beside its place, the camera is hardly worse than with the usual mistakes. 1 degree is 10 pixels, or 13 mm of table. An SO-101 already missed a quarter of
  the cubes with 10 mm.
- So a calibration should be right to about 5 mm on the table, which is 0.4 degrees from this far away. `ropaca calibrate` ends with a check that says how many millimetres it is off. It has never been
  tried with a real camera.

## The network's answers

The network after 10,000 steps, which picks up 12 of 40 cubes with its camera in the usual place. It got pictures of the same 114 moments from 20 scenes, before the grasp, from a camera that was moved in a random direction. How
far from its answer to the real picture does it send the hand within the next second? The middle value, and what 9 of 10 stay below. Other noise in the same picture changes less than 1 mm.

| Moved and turned | Not corrected | **Corrected** | Corrected, but with the real arm | Real, but with the arm from the corrected picture |
|---|---|---|---|---|
| not at all | 0 / 0 mm | **2 / 4 mm** | 1 / 4 mm | 1 / 2 mm |
| 2 cm | 2 / 4 mm | **2 / 5 mm** | 1 / 5 mm | 1 / 4 mm |
| 5 cm | 3 / 10 mm | **3 / 7 mm** | 1 / 4 mm | 3 / 7 mm |
| 10 cm | 6 / 18 mm | **4 / 11 mm** | 1 / 4 mm | 4 / 10 mm |
| 20 cm | 13 / 33 mm | **7 / 18 mm** | 2 / 4 mm | 7 / 18 mm |
| 30 cm | 19 / 38 mm | **8 / 25 mm** | 2 / 5 mm | 8 / 23 mm |
| 5 degrees | 24 / 47 mm | **2 / 5 mm** | 1 / 5 mm | 1 / 3 mm |
| 10 cm and 5 degrees | 24 / 47 mm | **4 / 9 mm** | 1 / 4 mm | 4 / 9 mm |
| 20 cm and 5 degrees | 25 / 50 mm | **7 / 16 mm** | 2 / 4 mm | 7 / 15 mm |

- **This answers the open question: the network does look at the arm,** although it hears the joint angles. Nearly all of what is still wrong after the correction comes from the leaning arm, and hardly any from the cube.
- The last two columns are no camera that anyone could have. They are put together from two pictures, to see where a difference comes from.

## The network at work

This is the network after 10,000 steps of training. The version after 30,000 got 17 of 40 in the usual place, and this one 12. In the same scenes that can't be told apart (p = 0.4), so we kept the one that also gave the
answers above. 40 scenes for each case, seeds from 2,000,000, and the camera moved in a direction that is random for each scene. 760 runs, all simulated. They are in [runs.jsonl](runs.jsonl), and `try_moved.py show` makes the table.

The two cases with 5 degrees weren't in the plan. They were added when the first pictures had shown how much a turn matters, before any run of the network.

"Beside" is how far from the middle of the cube the hand was at its lowest, the middle value of 40.

| Moved and turned | Not corrected | Beside | **Corrected** | Beside | With the real arm | Beside |
|---|---|---|---|---|---|---|
| not at all | 12 (18-45%) | 13 mm | **9 (12-38%)** | 14 mm | | |
| 2 cm | 11 (16-43%) | 14 mm | **10 (14-40%)** | 15 mm | | |
| 5 cm | 10 (14-40%) | 16 mm | **5 (5-26%)** | 16 mm | | |
| 10 cm | 5 (5-26%) | 22 mm | **3 (3-20%)** | 20 mm | 13 (20-48%) | 13 mm |
| 20 cm | 1 (0-13%) | 41 mm | **3 (3-20%)** | 28 mm | 13 (20-48%) | 14 mm |
| 30 cm | 0 (0-9%) | 50 mm | **4 (4-23%)** | 36 mm | 14 (22-50%) | 13 mm |
| 5 degrees | 0 (0-9%) | 65 mm | **11 (16-43%)** | 17 mm | | |
| 10 cm and 5 degrees | 0 (0-9%) | 65 mm | **4 (4-23%)** | 17 mm | | |

"With the real arm" was added after the network's answers had shown where the mistakes come from. The corrected picture gets the pixels of the arm from a second camera in the training's place, which only a simulation has. It says what a perfect picture of the arm
would bring, and not what ropaca can do.

**Against the rule from before:**

| Rule | Result |
|---|---|
| At least 10 of 40 in the usual place | 12, so the network is just strong enough |
| The correction does no harm in the usual place: at least 8 | 9. **Fine** |
| **Yes** at 10 cm: at least 8 corrected, fewer than 4 not corrected | 3 and 5. **Missed.** 20 cm: 3 and 1. 30 cm: 4 and 0. Missed as well |
| **Partly**, the same at 2 or 5 cm | Missed. At 2 cm there is nothing to repair (10 with, 11 without), at 5 cm it is 5 and 10 |
| **No**: fewer than 4 corrected at 5 cm | 5, so not this either. The rule had a hole between "partly" and "no", and the result is in it |

So for a camera that has moved, the honest answer is: **no, not with the plane alone.** For one that is only turned, the numbers would be a yes (11 and 0), but the rule said nothing about turns.

**What can be told apart,** by counting the scenes in which only one of two worked:

- Corrected or not, turned by 5 degrees: 11 to 0, p = 0.001.
- The real arm or the leaning one: 10 to 0, 10 to 0 and 11 to 1 at 10, 20 and 30 cm, p < 0.01 each.
- The usual place, or corrected at 10, 20 or 30 cm: p is 0.01 to 0.02, so the loss is real.

**What can't:** 12 and 9 in the usual place. 5 and 10 at 5 cm (p = 0.23), so we don't know whether the correction does harm there. Corrected or not at 10 and 20 cm. 13 with the real arm and 12 in the usual place.

## What would go into ropaca

1. **The function is there:** `ropaca.perception.viewpoint.seen_from`, with tests. Nothing calls it yet. It takes 0.1 s for a picture of 640x480, and a network looks about once a second.
2. **Manifest:** `trained_on.cameras`, for each role the size, lens, position and rotation, like a camera in `calibration.yaml`. `ropaca train` can copy it from the calibration, as it is the same camera.
3. **Session:** one line in `_act`, after `_look`, if the manifest has that place. The comparison before a run on a real arm (`as_in_training`) should show the corrected picture too.
4. **What to say.** Turned, or moved by 2 cm or so: it works as before, in simulation. From 5 cm on, ropaca should say how far the camera is from its place in the training, that the skill will probably work much worse, and which way
   to move it back. It should refuse if the camera doesn't see all of the skill's region.
5. **Before "anywhere": the arm.** For each pixel where the arm would be in the training's picture, the model of the arm and its joint angles give the point in space. Its colour comes from the present picture if the camera sees that point, and
   from the model if not. Where the leaning arm was, the table's colour goes. Everything for it is in ropaca already (MuJoCo and the arm's model). What it can bring at best is the column "with the real arm".

## What nobody knows

- **Anything about a real camera.** The table here is plain and the lens bends nothing. On a table with things on it, the repeated edge will look wrong. A real arm's model and joint angles are never exact.
- Whether a better network needs the arm's picture as much. This one picks up 30%. Repeat the table with a later version:
  `python experiments/any-camera/try_moved.py runs SKILL --save FILE`, and `answers` in the same way.
- Whether a network that saw a moved and corrected camera in its training would learn to ignore the arm. That is the other way, and needs a new training.
- Other arms, taller things than cubes, and a camera on the other side of the table.
