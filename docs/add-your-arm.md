# Add your arm

A robot skill runs on every arm that can do what it needs. ropaca finds that out from the arm's **profile**, a page of text
that says how long the arm is, how far its joints turn and which servos it has. This page is about making one, and about
sharing it with others who have built the same arm.

**Untested on hardware:** nobody has set up a real homemade arm with ropaca yet. All of this was only tried with simulated ones.

| Your arm | What to do |
|---|---|
| SO-101 | It is there already: `ropaca setup` |
| Built at home, with hobby servos | [Let `ropaca setup` measure it](#a-homemade-arm-with-hobby-servos) |
| Runs in ROS 2 already | [Connect it through the bridge](../ros/README.md) |
| Someone gave you a folder for it | [Import it](#an-arm-that-someone-else-has-described) |
| Another one, with a URDF or MuJoCo model | [Write its profile](#an-arm-that-has-a-model). ropaca can simulate it |

## A homemade arm with hobby servos

You need no model and no programming. Measuring the arm takes a ruler and about half an hour, and the first time with all
its checks about three hours. The arm has to be like this:

- It has a gripper with two fingers, and 4, 5 or 6 joints in this order, from the table up:

  | Joints | |
  |---|---|
  | 4 | base, shoulder, elbow, wrist |
  | 5 | base, shoulder, elbow, wrist, and a hand that turns |
  | 6 | base, shoulder, elbow, a forearm that turns, wrist, and a hand that turns |

  The wrist tips the hand up and down. A hand that turns does it like one with a screwdriver.
- It can stand straight up, and all joints can turn both ways from there. For that, its parts are screwed on while the servos are in
  the middle. The checklist shows how `ropaca setup` brings them there.
- Its wrist bends far enough forward to point the hand straight down. So mount the hand in such a way that it leans forward by
  30 to 45 degrees while the wrist's servo is in the middle.
- An ESP32 moves its servos. The [wiring guide](wiring.md) shows how to connect them.

Go through the [checklist](hardware-checklist-homemade.md) step by step, best before you screw the arm together. It begins with one
servo on its own. In short:

```bash
uv tool install "ropaca[camera,flash]"
ropaca flash                 # puts our program on the ESP32
ropaca setup --arm homemade  # asks for lengths, and lets you turn each joint with the arrow keys
ropaca control --sim         # shows the arm that came out of it
```

`ropaca setup` draws a simple model from your lengths. Then it checks it: you bring the fingertips to the four corners of a sheet of
paper, and it says how many millimetres they are off.

### How long should it be?

If you are still building, think about what the arm should do. `pick-cube` needs 5 joints and a gripper that opens 35 mm. It also needs a
hand that can point straight down everywhere from 17 to 30 cm in front of the base. These lengths can do that if the elbow and the
wrist bend forward by 90 degrees:

| From the table to the shoulder | Shoulder to elbow | Elbow to wrist | Wrist to fingertips |
|---|---|---|---|
| 95 mm | 140 mm | 130 mm | 130 mm |

In simulation, an arm like this picked up the cube in 20 of 20 tries. A real one also has to be strong enough: longer arms need stronger
servos at the shoulder. `pick-cube` also needs a camera that looks at the table, and `ropaca calibrate` finds out where it stands.

Once the arm is set up, ropaca says which robot skills suit it:

```bash
ropaca list --arm my-arm
```

## Share it

```bash
ropaca profile export --author "your name"
```

This makes a folder with the profile, the model and nothing else. It contains no port, no camera and no zero points, because those belong to
your own arm. Look at it before you give it to anyone:

- `display_name` is what others see. "My arm" says little, and "Printed arm with MG996R servos, 40 cm" says more.
- `license` says what others may do with it. `CC0-1.0` allows everything.
- `limits_deg` is how far the joints of *your* arm turn. Others measure their own, and ropaca uses whichever is less.

There is no place yet where all shared arms are listed. [It is planned](../ROADMAP.md). Until then, send the folder or put it on
GitHub. If you have tested a robot skill with your arm, [you can send the results](share-a-skill.md#send-your-results). The arm's
description goes with them.

## An arm that someone else has described

```bash
ropaca profile import ./their-arm
ropaca control --sim --arm their-arm   # look at it in simulation first
ropaca setup --arm their-arm
```

Their lengths are used, and only your servos are measured, because no two arms are screwed together in quite the same way.
Plug your servos in as the profile says. `ropaca setup` shows the list, and checks it.

## An arm that has a model

Make a folder with the model and a `profile.yaml`. [This page](profile-yaml.md) has a whole example and all fields. Then:

```bash
ropaca profile validate ./my-arm    # finds mistakes, and says how to correct them
ropaca control --sim --arm ./my-arm # do the joints turn the right way, and does the hand point where it should?
ropaca list --arm ./my-arm          # which robot skills suit it?
ropaca test pick-cube --object "red cube" --arm ./my-arm --sim
```

**Whether ropaca can also move the real arm** depends on its `controller`:

- `serial_bus`: Feetech STS3215 servos.
- `firmware`: hobby servos on an ESP32. `ropaca setup` can only measure such an arm if its joints have the names from the table
  above. With all of them at 0, it has to stand straight up with its fingers side by side. More than 0 bends a joint forward (towards +x), or turns
  it anticlockwise, seen from above. `ropaca profile validate` says whether that is so.
- `ros2`: arms that run in ROS 2 already, through [the bridge](../ros/README.md). `ropaca setup --arm ros2` writes the whole profile.
- `sim`: only a simulated one.

## If something isn't right

| What you see | What usually helps |
|---|---|
| "the hand can't point straight down" | Take the hand off its servo, and screw it on again so that it can bend further forward |
| Fingertips are more than 8 mm off | Measure the lengths again, from the middle of one screw to the middle of the next. Then the joint that is furthest off |
| A servo hums at its end | Do that joint again, and stop earlier |
| "seems to count backwards" | That joint was measured the wrong way round. Left and right are as seen from behind the arm. Run `ropaca setup` again: it only measures that joint anew |
| Joints jump when they switch on | Bring the arm closer to its home pose first |
| All joints jump when the power comes back | Run `ropaca stop --release` before you switch it on again |

[Here are more problems](troubleshooting.md), such as an arm that isn't found or doesn't move. For anything else,
[tell us](https://github.com/rohitjg13/ropaca/issues).
