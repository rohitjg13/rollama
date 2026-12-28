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
