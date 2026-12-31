# One network for several arms, with the camera nearly anywhere

**The goal:** a skill is trained once. Then it works on several robot arms, with the camera wherever it stands, and nobody has to train it again.

**Everything here is simulated and untested on hardware.** This page is about the first version of the network, `pick-red-cube` 0.2.0. A better one comes with ropaca now, and [the next experiment](../stack/README.md) says how it was made.

## In short

**The idea.** A network that learned to pick up a cube with one arm and one place of the camera fails with any other: all its pictures showed that arm, from that place. So here **the network never sees an arm.** ropaca hides the real one in the camera's picture, turns the picture into the one of a standard camera, and draws the same simple hand for
every arm. The network says where this hand should go next, and ropaca works out the joints of the arm.

![What the camera sees and what the network gets, for five arms and three places of the camera](sheet.jpg)

From top to bottom: SO-101, ReactorX-200, WidowX 250 S, Franka Panda, and the Gen3 lite that is held out. From left to right, three places of the camera, and for each what the camera sees and what the network gets. In the second, the camera has moved by 19 cm and turned by 5 degrees; in the third, by 30 cm
and 5 degrees. The hand is in the same place everywhere, and so are the cubes.

**What came out,** for one task: picking up the red cube. All of it is simulated, and nobody has tried it on a real arm.

| Arm | In the training? | Worked, in ropaca itself |
|---|---|---|
| SO-101 | yes | 64 of 100 |
| ReactorX-200 | yes | 98 of 100 |
| WidowX 250 S | yes | 98 of 100 |
| Franka Panda | yes | 73 of 100 |
| ViperX 300 S | **no** | 97 of 100 |
| UFACTORY xArm 7 | **no** | 94 of 100 |
| Kinova Gen3 lite | **no** | 56 of 100 |
| ARX L5 | **no** | 88 of 100 |

- **One network moves eight kinds of arm,** and it has seen examples of only four. Nothing in it belongs to these eight, so others that fit can try it too. That is 668 of 800 scenes. The last two arms only work since [two corrections](#7-why-two-arms-were-weak) in ropaca,
  which we found with these very arms. So they were new for the network, but not for us.
- **By the rules that we had written down before, the answer was only "partly".** In [the final test](#6-the-final-test), before these corrections, the Gen3 lite got 35 of 100, and a yes took 50.
- **The camera can stand somewhere else.** Moved by 10, 20 and 30 cm, the network got 125, 127 and 117 of 160 with the four arms of the training, and 123 with the usual camera.

**What doesn't work so well.**

- **The SO-101 only gets the cube in about 6 of 10 scenes.** Its hand comes down about 1 cm beside the cube. Hands with two moving fingers push the cube to the middle. One finger of the SO-101 doesn't move.
- **Remembering what the arm hides** didn't help a network that hadn't learned with it. [A new one](#8-a-magnifying-glass-for-the-last-centimetres) might profit.

**What is still open:** a real arm, a second task, and an arm that was new for us as well.

The picture, the hand and both corrections are part of ropaca now. The scripts for the examples and the training are in this folder.

**A few words that come up often:**

| | |
|---|---|
| Scene | A table with cubes in random places. Its seed is its number, and the same seed always gives the same scene |
| Step, version | A step is one small correction in the training. A version is the network after so many steps: 040000 is the one after 40,000 |
| Eye | The part of the network that looks at the picture. It is trained first and on its own |
| Held out | An arm that the network has never seen, and that nothing was chosen or changed with |
| 9 mm (17) | 9 mm in the middle case: half of the runs were better. In 9 of 10 it was at most 17 mm |

The rest of this page is in the order in which it happened. What was written before a result says so and hasn't been changed since.

1. [The plan](#1-the-plan), with what would mean yes or no
2. [Pictures, examples and arms](#2-pictures-examples-and-arms): is everything right before a network learns from it?
3. [The first training](#3-the-first-training)
4. [Why the SO-101 misses](#4-why-the-so-101-misses)
5. [The second training](#5-the-second-training-an-eye-that-learns-the-turn), with an eye that learns the turn
6. [The final test](#6-the-final-test)
7. [Why two arms were weak](#7-why-two-arms-were-weak), and what helped
8. [A magnifying glass for the last centimetres](#8-a-magnifying-glass-for-the-last-centimetres): an idea that no network has learned with
9. [How to do all this yourself](#9-do-it-yourself)

## 1. The plan

*This part was written before the first picture was made. One step came in when the first pictures were there, and before any example or training: the shadows (step 4). The answers and their limits haven't been touched.*

Two experiments ended at the same place. [any-arm](../any-arm/README.md) made a network that hears and says only where the hand is, and no joint angles. But it still sees which arm it is.
[any-camera](../any-camera/README.md) turned the picture of a moved camera into the one of the training's camera. That worked for all that lies on the table, and failed because of the arm.

So here the network never sees an arm. ropaca hides the real one and draws the same simple hand for every arm.

### The picture

One function makes it from the camera's picture and its calibration, the arm's model and joint angles, and the six numbers of the hand. It is the same code for the examples and at work.

1. **Make it small:** 320 pixels wide, each the mean of those that it replaces.
2. **Find the arm.** MuJoCo draws the arm's model with these joint angles, as this camera would see it. All that belongs to the arm is hidden, and 3 pixels more around it, because the calibration is never exact.
3. **Turn it into the picture of a standard camera,** with `seen_from` from any-camera, half a cube above the table. The standard camera is the one that the simulated SO-101 has. All arms get this one, wherever their own camera stands.
4. **Take away the shadows.** The arms throw very different ones, and the Panda's covers a quarter of the table. What has the table's colour and is only darker gets the table's colour. So black and grey things would vanish too, but the cubes have colours.
5. **Fill what is hidden,** and what the camera didn't see, with the colour beside it in the same row. In the standard picture, a row runs from left to right over the table. So the table is filled with table, and what is behind it with what is behind it.
6. **Draw the hand** in thin black lines, with the standard camera's lens: four fingers of 4 cm around the place between the fingers, a square that joins their tips, and a small cross on the table below. The lines don't hide a cube.
   Four fingers and not two, because the network's numbers can't tell a hand from one that has made a quarter turn, and the same numbers should always give the same picture. How far they are open is the hand's number from 0 to 1, times 7 cm for every arm.

The numbers going in and out are those of any-arm: `x`, `y`, `z`, `turn_cos`, `turn_sin` and `gripper`.

**What this can't bring back:** a cube that is behind the arm. Whether one is depends on the arm and on the camera's place.

### The examples

The arms, seeds and pushes of any-arm: 150 examples each of the SO-101, ReactorX-200, WidowX 250 S and Franka Panda. The **Kinova Gen3 lite is held out**: nothing of it goes into the training, and nothing is chosen with it.

The camera stands somewhere else in each example. In a third of them it is in its usual place. In the others it has moved by up to 30 cm in any direction, still aimed at the same point, and is then turned by up to 5 degrees about any axis.
The simulated camera's calibration errors stay on, as well as its noise. So the network sees how things lean that aren't flat, and learns what to make of it.

### Before the training

- The same table with two different arms has to give nearly the same picture, and so does a moved camera. The tests say how nearly.
- Playback: where the hand should have been in an example goes through the same code as a network's answers. All five arms have to pick up at least 9 of 10, or no network can.

### What would mean yes or no

1. Choose the checkpoint with the four training arms only: 40 scenes each, seeds from 2,000,000, camera in the usual place.
2. Then, once, with seeds from 3,000,000. Whatever comes out gets published. "Usual" is the camera in its usual place.

**Several arms:** 100 scenes for each of the five arms, usual camera. `T` is the mean of the four training arms, and `G` the Gen3 lite's number, both of 100.

| Result | Answer |
|---|---|
| `T` below 50 | **Says nothing.** The network hasn't learned the task yet |
| `T` at least 50, `G` at least 50 | **Yes**, for an arm like the Gen3 lite. This is always at least half of `T` |
| `T` at least 50, `G` from 10 to 49 | **Partly** |
| `T` at least 50, `G` below 10 | **No**, not like this |

**A camera somewhere else:** moved by exactly 10, 20 and 30 cm in a direction that is random for each scene, and turned by a random angle of up to 5 degrees. `U` is how many worked with the usual camera, and `K` how many in the same scenes with the moved one.

| Result, for each of the three distances | Answer |
|---|---|
| `U` less than half of the scenes | **Says nothing** |
| `U` at least half, `K` at least two thirds of `U` | **Yes**, up to this far, if the shorter distances are a yes too |
| `U` at least half, `K` at least one third of `U`, but less than two thirds | **Partly** |
| `U` at least half, `K` less than one third of `U` | **No** |

This is judged twice: for the four training arms together (the first 40 scenes of each, so 160), and for the Gen3 lite (its 100). The second one is the goal itself: a new arm **and** a moved camera.

The two tables cover every possible result. If `G` is a yes and the Gen3 lite's camera is a yes at 30 cm, one skill moves several arms with the camera nearly anywhere, in simulation.

To compare with: `pick-red-cube`, which learned joint angles on the SO-101 alone, gets 17 of 40 after 30,000 steps (12 after 10,000). With its camera 10 to 30 cm away, it gets 10 of 120, and on another arm it can't run at all.

## 2. Pictures, examples and arms

*From here on, all was written later.*

### The same picture for every arm?

The picture is made by `ropaca.perception.standard`, and `ropaca.runtime.hand` turns the numbers into joint angles. `ropaca run` uses the same code, once there is a robot skill for it.
[The decisions](../../docs/decisions.md) say how.

How many of the network's pixels differ clearly (by more than 40 of 255), with the hand and the cubes in the same places:

| | Differ |
|---|---|
| Two arms, any two of the five | 0.00 to 0.14% |
| The camera in its place, or moved by 11 to 30 cm and turned by 3 to 5 degrees | 0.2 to 0.5% |

The held-out arm is no further from the others than the Panda is. What is left are edges of cubes. The tests check this for three arms and three places, and once more with a lens that bends.

**What still tells the arms apart:** how much of the red cube they hide. In the last column, the Panda's hand covers it completely. In the moments before the grasp, the two black hands hide nearly all of it even from the usual place.

### The examples

600 examples with 57,269 pictures, 41 MB: 150 for each of the four arms, and the same movements as in any-arm. Five more runs with the Panda failed and were left out. They took 1 hour and 43 minutes on a busy Mac with 16 GB, in two halves at
the same time (`--only`), which were then merged. Something in it keeps about 9 MB for each example, so for many more, make them in parts.

Before anything learned from them, we checked:

- Each scene is as long as its example, and all numbers are finite.
- Where the hand closes, the cube is 3 mm away in the middle case, and at most 7 mm in 19 of 20.
- In the first picture of 60 examples, the red cube is where it should be: 1.3 pixels off, and at most 2.0 in 9 of 10. That includes the moved cameras.
- No black is left of any arm.

### Can the arms do it at all?

Playback, 10 scenes for each arm, seeds from 2,500,000: what the hand should have done in an example, through the same code as a network's answers. At least 9 of 10 had to work.

| Arm | Usual camera | Camera moved by 30 cm and turned by up to 5 degrees |
|---|---|---|
| SO-101 | 10 of 10 | 10 of 10 |
| ReactorX-200 | 10 of 10 | 10 of 10 |
| WidowX 250 S | 10 of 10 | 10 of 10 |
| Franka Panda | 10 of 10 | 10 of 10 |
| **Gen3 lite, held out** | 10 of 10 | 10 of 10 |

This only tests the way from the numbers to the arm, and that the pictures can be made meanwhile. Nothing looks at them here, so the camera can't matter yet.

The Panda has a weakness that no network can help: with a cube close to its base, two of its joints turn about nearly the same line, and in the simulation they swing against each other. The hand then shakes by up to 3 cm. It still picked up the cube each time, because it opens wide.

## 3. The first training

First the eye learns where the red cube and the drawn hand are. It is a ResNet-18 that begins with random numbers. This took 46 minutes on the Mac's graphics chip. In scenes that it hadn't learned from, with all four arms and the camera anywhere up to 30 cm away, it then
says where the cube is to **2.5 mm** (5.7 mm in 9 of 10). The eye before `pick-red-cube`, with the usual pictures, one arm and one camera place, got to 6.4 mm (15.5). Then ACT learns the movements, from this eye, with the settings that worked best for `pick-red-cube`.

### The versions

Usual camera, seeds from 2,000,000, simulated ([runs.jsonl](runs.jsonl)). Behind each number of successes: how far beside the cube the hand is when it closes, and how differently it is turned, each in the middle case.

| Steps | SO-101 | ReactorX-200 | WidowX 250 S | Franka Panda | Together |
|---|---|---|---|---|---|
| 10,000 | 2 of 20 (14 mm, 22 degrees) | 18 of 20 (16 mm, 22 degrees) | 17 of 20 (14 mm, 27 degrees) | 12 of 20 (15 mm, 23 degrees) | 49 of 80 |
| 20,000 | 23 of 40 (9 mm, 23) | 40 of 40 (10 mm, 20) | 35 of 40 (11 mm, 18) | 30 of 40 (14 mm, 20) | 128 of 160 |
| 30,000 | 15 of 40 (8 mm, 21) | 39 of 40 (12 mm, 19) | 40 of 40 (9 mm, 17) | 28 of 40 (12 mm, 24) | 122 of 160 |
| 40,000 | 19 of 40 (9 mm, 15) | 40 of 40 (11 mm, 14) | 39 of 40 (10 mm, 18) | 22 of 40 (19 mm, 24) | 120 of 160 |
| 50,000 | 16 of 40 (10 mm, 15) | 40 of 40 (11 mm, 17) | 40 of 40 (12 mm, 20) | 35 of 40 (13 mm, 20) | 131 of 160 |

- **It learns.** One network moves four arms, and picks up the cube in most scenes.
- **After 20,000 steps, more of them hardly help.** The version after 10,000 steps was only tried in 20 scenes for each arm. Even if all of the other 80 had worked, it wouldn't be the best.
- **It aims about equally well with all four.** The two-sided hands forgive a hand that is 1 cm beside the cube, because both fingers push it to the middle. The SO-101's doesn't: one of its fingers doesn't move and stands 12 mm from the cube, and with places that were all 10 mm wrong, it missed 5 of 20 even in the
  playback of any-arm.
- **It learns the place, and hardly the turn.** A cube looks the same after a quarter turn, so by guessing, the hand would be turned wrongly by 22.5 degrees in the middle case, and by less than 10 degrees in 36 of 160 runs. After 50,000 steps, it is 47 of 160.
- `pick-red-cube`, with joint angles and the SO-101 alone, picked up 12 of 40 after 10,000 steps and 17 of 40 after 30,000.

### With the camera somewhere else

The version after 40,000 steps, the same 20 scenes for each arm, once more with the camera moved by 30 cm in a random direction and turned by up to 5 degrees. Seeds from 2,000,000, simulated.

| Arm | Usual camera | Moved by 30 cm | Only worked with the usual one | Only with the moved one | Place wrong by, usual and moved |
|---|---|---|---|---|---|
| SO-101 | 10 of 20 | 12 of 20 | 6 | 8 | 8 and 9 mm |
| ReactorX-200 | 20 of 20 | 17 of 20 | 3 | 0 | 10 and 12 mm |
| WidowX 250 S | 20 of 20 | 20 of 20 | 0 | 0 | 9 and 8 mm |
| Franka Panda | 12 of 20 | 17 of 20 | 0 | 5 | 15 and 16 mm |
| Together | 62 of 80 (likely 67-85%) | **66 of 80** (73-89%) | 9 | 13 | |

**Moving the camera by 30 cm costs nothing that 80 scenes could show.** `pick-red-cube`, which sees the arm, went from 12 of 40 to 4 of 40 in a similar test (30 cm, not turned), although its pictures were corrected as well. What made the difference: no arm in the picture, and examples from many places of the camera. This isn't the final test. That
one has its own seeds and rules, and also 10 and 20 cm and the Gen3 lite.

## 4. Why the SO-101 misses

In the two SO-101 runs that we looked at closely after 10,000 steps, the hand was within 3 mm of the cube while it was 7 cm above it, and drifted 8 mm away on the way down, where the arm hides the cube. That gave us the first idea.

### An idea: remember what was there

*This part, up to the results, was written before the first run with it.*

**Why.** On its way down, the arm hides the cube, and hidden places get the table's colour. So the cube vanishes from the picture just when the aim matters most. But what lies on the table doesn't move while the hand comes down.

**What changes.** A hidden place gets the colour that was last seen there, in the standard picture. Only if nothing has been seen there yet, it gets the table's colour as before. Once a place is visible again, the new picture counts. The hand is drawn on top, as always.

What could go wrong, and what we do about it:

- **Something from another run.** The memory belongs to one run and begins empty.
- **A cube in the hand.** Its old picture would stay on the table under the hand, as if it had been missed. So the memory only counts while the hand is open. When the hand closes (below 0.9 of its opening), all is forgotten, and hidden places get the table's colour until it opens again. From then on, nothing changes compared with before.
- **A cube that gets pushed.** For a moment there may be two: the old one under the arm, and what is visible of the new one. We leave that.
- **A camera somewhere else.** It stands still during a run, so a cube leans in the same way in every picture. The memory works as in the usual place.
- **The network has never seen this.** In its examples, the cube vanishes. So this may help or do harm, and only a test can tell.

**How we judge it.** Version 010000, usual camera, the same 20 scenes as above for each of the four training arms (seeds from 2,000,000), with and without. We count the scenes that only worked with the memory and those that only worked without it. For the SO-101, `p` is how likely such a
difference would be by chance (two-sided sign test). For the other three arms together, 60 scenes, it is enough that they don't lose more than 3 on balance.

| SO-101 | Other three arms | Answer |
|---|---|---|
| More work with it, and `p` below 0.05 | lose at most 3 on balance | **It clearly helps.** It stays on for all further tests |
| More work with it, and `p` below 0.05 | lose more than 3 | It helps one arm and harms the others. It stays off, but is worth a training of its own |
| Anything else | anything | **It doesn't clearly help.** It stays off, and we look for where the SO-101 loses its aim |

With 2 of 20 without it, the SO-101 needs at least 6 more scenes for the first line. How far beside the cube the hand comes down is told as well, but doesn't decide.

#### What came out: it changes nothing

The same 20 scenes for each arm, version 010000, usual camera, simulated ([with memory](runs-memory.jsonl), [without](runs.jsonl)):

| Arm | Without | With memory | Only worked with it | Only without it | Beside, without and with |
|---|---|---|---|---|---|
| SO-101 | 2 of 20 | 1 of 20 | 1 | 2 | 15 and 15 mm |
| ReactorX-200 | 18 of 20 | 18 of 20 | 0 | 0 | 16 and 15 mm |
| WidowX 250 S | 17 of 20 | 17 of 20 | 0 | 0 | 14 and 14 mm |
| Franka Panda | 12 of 20 | 12 of 20 | 3 | 3 | 15 and 17 mm |

By the table above, this is the last line: it doesn't clearly help, so it stays off. As nothing else uses it, its code is gone again. The cube that vanishes isn't what costs the SO-101 its aim.

### Where it loses its aim

All with version 010000, the usual camera and the seeds for choosing a version, simulated.

**The hand is in nearly the right place, and turned at random.** When it closes, the SO-101's hand is 14 mm beside the cube and turned 22 degrees differently from it (the middle of 20 runs). Guessing would give 22.5, as a cube looks the same after 90. The ReactorX-200's hand is turned just as wrongly, but its two fingers straighten the
cube as they close. In the examples, the teacher's hand is wrong by 0.2 degrees.

**What each mistake costs.** We put the truth from the simulation into the network's answers. That is cheating, and only shows what would be gained. 20 scenes, SO-101:

| The network's own answers | with the true turn | with the true place | with both |
|---|---|---|---|
| 2 of 20 | 6 of 20 | **14 of 20** | 15 of 20 |

So the turn isn't learned at all, but the place costs more. From above 5 cm, where it sees the cube well, the network sends the hand about 9 mm beside it. The eye alone knew the place to 2.5 mm. So the eye isn't what limits the place: the rest of the network doesn't make full use of it yet.

**Can the turn be seen in this picture?** A cube is only 10 pixels wide in it (8 to 11). We measured its turn by its outline, with the geometry in `ropaca.perception`, in the first pictures of 300 examples, as they are after the video:

| Camera | Turn wrong by, middle case (9 of 10) | Place wrong by |
|---|---|---|
| in its usual place | 1.0 degrees (3.0) | 3.3 mm (6.1) |
| moved by up to 10 cm | 1.3 degrees (4.5) | 3.1 mm (6.1) |
| moved by 10 to 20 cm | 5.6 degrees (24) | 2.9 mm (4.9) |
| moved by 20 to 30 cm | 16 degrees (32) | 2.6 mm (6.4) |

So the picture shows the turn, and needs no more pixels for it. With a camera that stands further away from its usual place, the cube leans, and this simple measurement takes that for a turn. A network could learn to tell the two apart, but nothing has shown yet that ours does.

**Does the turn matter more once the place is better?** We looked at the SO-101's runs with the versions after 20,000, 40,000 and 50,000 steps. With a hand that was turned wrongly by less than 15 degrees, 29 of 51 worked, and with more, 29 of 69. So a better turn probably helps, but this doesn't prove it, and it won't be enough alone.

## 5. The second training: an eye that learns the turn

`eye.py` now also learns the cube's turn, as the cosine and sine of four times the angle in the base frame, as the network says it. It says the same for all four quarter turns, and agrees with how the teacher's hand is turned when it closes, to 0.2 degrees. Its old head could only say where something is, so it has a new one that also takes what
the ResNet sees there.

### The plan for this eye

*Written before this eye was trained.*

**The picture shows the turn,** also when the camera stands elsewhere. A small network got only the 48x48 pixels around each cube, and the examples of the training. After a few minutes on the processor it knew the turn to 2.1 degrees in 48 new scenes (5.0 in 9 of 10): 1.6 with the usual camera, and 2.3 with one that has moved by 15 to
30 cm. The simple measurement above did worse there, because it takes the lean of a cube for a turn. So the picture needs neither more pixels nor a closer look. What was missing is that nobody asked the eye for the turn.

**What is new in `eye.py`:**

- It has to say how the red cube is turned, as the cosine and sine of four times the turn, and that counts as much as the place.
- It says so from the last and coarsest layer of the ResNet, on purpose. The rest of the network only gets this layer, so the turn has to be in there. A finer one would make the eye's own lesson easier and help nobody.
- There are only 552 cubes to learn from. So in two of three pictures, the whole table is moved by up to 4 cm, turned by up to 23 degrees and perhaps mirrored, and the place and the turn change with it. As a homography, this is exact for the plane that the standard picture is made for.

**When it is good enough:** in the 48 scenes that are held back, in the middle case, the place is wrong by **at most 3 mm and the turn by at most 8 degrees.** Then the network begins again with it, from step 0. With anything else, `eye.py` ends with an error, and the old training goes on. The eye before it got to 2.5 mm, and was never asked
for the turn.

**If it misses the limit,** the limit stays, and the eye gets a few more rounds: `eye.py DATA OUTPUT --more 5`, in small steps that get smaller, and with two of three pictures as they are, because that is how the network will see them. *Written after round 6 of 15 (10.0 mm and 4.3 degrees), before the end was known.* The same 48 scenes
judge it again. If it comes to that, they were used to decide when to stop, and the eye's number is a little too good. The network's own tests are in other scenes.

### What came out: it missed the limit twice, and we went on anyway

*Written when both results were known, and the network's training had just begun.*

The limit was 3 mm and 8 degrees, both in the middle case. In the 48 scenes that are held back:

| | Place wrong by (9 of 10) | Turn wrong by (9 of 10) | By the limit |
|---|---|---|---|
| after 15 rounds | 3.5 mm (6.9) | 1.2 degrees (3.9) | **not good enough**, by 0.5 mm |
| after 5 more rounds | 3.1 mm (6.4) | 1.0 degrees (3.3) | **not good enough**, by 0.1 mm |

The turn was far inside the limit both times, and the place missed it both times. In the five extra rounds the place was wrong by 3.6, 3.3, 3.1, 3.0 and 3.1 mm. The last round counts, and not the best one.

By our own rule, the network shouldn't have begun again with this eye. **It did all the same.** The coordinator of these experiments decided that, and no measurement did. The reasons:

- The limit was there to save time, and not to judge a result. The network is judged by its own tests, and their rules haven't changed.
- What the eye knows of the place isn't what holds the network back. The eye before was at 2.5 mm, and after 20,000 steps the hand still came down 9 to 14 mm beside the cube.
- The turn is what the eye was missing, and it went from guessing to 1 degree.

The limit stays as it was, here and in `eye.py`, which still calls this eye not good enough. As the same 48 scenes decided when to stop, its numbers are a little too good.

### The first version, after 10,000 steps

The same 20 scenes for each arm as with the first training after as many steps. Usual camera, simulated. In [runs.jsonl](runs.jsonl), the versions of this training begin with `5-`.

| Arm | First training | Second training |
|---|---|---|
| SO-101 | 2 of 20 (14 mm, 22 degrees) | 4 of 20 (17 mm, 3 degrees) |
| ReactorX-200 | 18 of 20 (16 mm, 22) | 15 of 20 (16 mm, 3) |
| WidowX 250 S | 17 of 20 (14 mm, 27) | 17 of 20 (15 mm, 4) |
| Franka Panda | 12 of 20 (15 mm, 23) | 12 of 20 (27 mm, 9) |
| Together | 49 of 80 | 48 of 80 |

**It has learned the turn, and picks up the cube no more often.** The hand is within 10 degrees of the cube's turn in 67 of 80 runs, and it was in 18 with the first training. But the place is no better, and 12 scenes only worked with the second training, 13 only with the first. In all 40 scenes for each arm, it is 87 of 160: SO-101 7, ReactorX-200 24,
WidowX 250 S 35 and Franka Panda 21. The first training learned the place mostly between 10,000 and 20,000 steps, so the next version tells more.

### All its versions

40 scenes for each arm, seeds from 2,000,000, usual camera, simulated:

| Steps | SO-101 | ReactorX-200 | WidowX 250 S | Franka Panda | Together |
|---|---|---|---|---|---|
| 10,000 | 7 | 24 | 35 | 21 | 87 of 160 |
| 20,000 | 18 | 33 | 34 | 29 | 114 of 160 |
| 30,000 | 20 | 34 | 39 | 28 | 121 of 160 |
| 40,000 | 20 | 39 | 40 | 31 | 130 of 160 |
| 50,000 | 12 | 39 | 39 | 29 | 119 of 160 |
| 60,000 | 23 | 37 | 39 | 28 | 127 of 160 |
| 70,000 | 17 | 40 | 40 | 31 | 128 of 160 |
| 80,000 | 23 | 35 | 39 | 32 | 129 of 160 |
| 90,000 | 31 | 39 | 40 | 30 | 140 of 160 |
| 100,000 | 22 | 40 | 40 | 31 | 133 of 160 |

The first training had 128 after 20,000 steps and 131 after 50,000. So for a long time, the new eye was no better, and in the end a little. The best of 15 versions is always a bit lucky, too.

## 6. The final test

It is the one in [the plan](#what-would-mean-yes-or-no), with scenes that nobody has seen, once. Before it, one version gets chosen.

**Two trainings, one choice.** *Written before any version of the second training was tried.* The first training was ended after 50,424 steps, and its last version is the one after 50,000. All versions of both trainings compete in the same way: 40 scenes for each of the four training arms, seeds from 2,000,000, usual camera. The one
with the most successes of 160 gets the final test. If several have the same number, it is the one whose worst arm does best, and then the one with fewer steps. The runs with a moved camera don't count for this choice.

### An addition to the final test: three more new arms

*Written after version 010000 had been tried on the four training arms, and before any run with these three.*

ropaca has got three more simulated arms meanwhile: the **UFACTORY xArm 7** (7 joints), the **ViperX 300 S** (6) and the **ARX L5** (6). The network has never seen them, and nobody has used them while building the picture or the hand.

- **The main answer stays as it was written before:** `G` is the Gen3 lite, 100 scenes, seeds from 3,000,000, once. Its table and the one for the camera don't change.
- **In addition,** each of the three gets the same one test: 100 scenes, seeds from 3,000,000, usual camera, with the same version. All three numbers are reported, whatever they are. They don't change the main answer.
- **Until then nobody runs anything with them.** They aren't used for choosing a version, and nothing in the picture, the hand or the training is changed because of them. Their profiles aren't in this branch before the final test.
- If the picture or the hand can't handle one of them, that is its result. It gets written down, and nothing is tuned for it.

### The code stays as it is

The Gen3 lite's one final test will be run with the code for the hand as it was before any of this. Meanwhile, somebody noticed with that very arm that its wrist can lean, because the hand changes to another quarter turn too late. That is repaired in ropaca itself, and not here: a repair that was
found with the held-out arm would make its test worth less.

### What came out: partly

The version after 90,000 steps of the second training was chosen, with 140 of 160. All 1,580 runs are in [checks.jsonl](checks.jsonl), also those with a moved camera. With the usual one, simulated:

| Arm | Worked, of 100 |
|---|---|
| SO-101 | 57 |
| ReactorX-200 | 91 |
| WidowX 250 S | 100 |
| Franka Panda | 65 |
| ViperX 300 S, never seen | 100 |
| UFACTORY xArm 7, never seen | 92 |
| Kinova Gen3 lite, never seen | 35 |
| ARX L5, never seen | 7 |

`T` is 78.25, and `G` is 35. **So by the table in the plan, the answer is "partly".** Of the three arms that were added later, two do as well as those of the training, and one hardly ever gets the cube.

**The camera: yes, up to 30 cm.** With the four arms of the training, 125, 127 and 117 of 160 worked with the camera 10, 20 and 30 cm away, and 123 in the same scenes with the usual one. For the Gen3 lite, it says nothing, because that got fewer than half with the usual camera (33, 23 and 31 of 100).

**The test itself broke off three times,** and each time we wrote down how to go on before we looked at the numbers of that arm: a run in which the script crashes counts as failed, and finished scenes aren't repeated. It crashed because the arm was still being held back in the end, because something had been pressed through the table, and because the arm hid the whole table
from the camera. That was 4 of the Gen3 lite's 100 runs with the usual camera, and 1 of the xArm 7's.

## 7. Why two arms were weak

*All of this came after the final test and changes nothing about it.*

We watched the Gen3 lite and the L5 look by look: where is the hand, and where does the network want it? Played back movements that were right worked in 19 and 20 of 20 scenes, so the arms can do it. Three things stood out:

- **The L5 hangs down.** Its hand is always about 1 cm nearer its base than it was told. The network goes on from there, and so the mistake grows with every look.
- **The Gen3 lite begins where the network has never been,** 33 cm above the table, and swings up and away at first.
- **Both may only move their hand at 0.25 m/s,** and all others at 0.5. So they don't keep up with what the network plans.

We tried three corrections in 20 scenes: **A**, every hand first goes to a place that is known from the examples; **B**, ropaca adds what an arm hangs down, after every look; **C**, slow arms get more time for the same way.

(Our first runs of A on the Gen3 lite were cut off too early, by a mistake of ours, and we repeated them.)

**The first attempt, A, failed.** It was the best in those 20 scenes. We had written down what it takes, in 100 new scenes for each arm: at least 50 for both weak arms, and no other arm may lose more than 5. The ViperX lost 26, and the WidowX and the Panda 6 each. **The second attempt, B and C together, passed**, with the same rule and other new scenes:

| Arm, of 100 | Before | With A | | Before | With B and C |
|---|---|---|---|---|---|
| SO-101 | 64 | 70 | | 61 | 64 |
| ReactorX-200 | 96 | 96 | | 98 | 99 |
| WidowX 250 S | 100 | 94 | | 99 | 96 |
| Franka Panda | 77 | 71 | | 71 | 68 |
| ViperX 300 S | 100 | 74 | | 100 | 99 |
| UFACTORY xArm 7 | 94 | 91 | | 94 | 95 |
| Kinova Gen3 lite | 45 | 68 | | 38 | 64 |
| ARX L5 | 5 | 90 | | 9 | 85 |

A network that isn't changed at all, and two corrections in ropaca that no arm is named in. In ropaca itself, and in 100 scenes for each arm that are new once more, it gets the numbers [at the top of this page](#in-short). There, the Gen3 lite's wrist is repaired too. The seeds: SO-101 526456, ReactorX-200 8909, WidowX 250 S 198710, Franka Panda 205174, ViperX 300 S 358679, UFACTORY xArm 7 969494, Kinova Gen3 lite 559672, ARX L5 396741.

## 8. A magnifying glass for the last centimetres

The first note about it, from before the second training:

**An idea for later, not built: a magnifying glass.** The lower part of the standard picture is always empty table. There, ropaca could draw the piece of table under the hand once more, from straight above, larger, and turned with the hand. A wrong turn would then be a crooked cube, and a wrong place a cube beside the middle, for every arm and
every camera. The network would still get one picture and the hand's numbers. It needs new examples (1 to 1.75 hours on this Mac), and then a new eye and network (1 hour, and 1 hour for each 10,000 steps). It is for the case that the eye with the turn isn't enough.

### The design

*This part was written before any of it was built or measured. The versions of both trainings that we had by then didn't have it.*

**Why.** The last centimetres decide, and there the network sees least. It looks once a second, so only 2 or 3 times below 8 cm. In 160 runs with the version after 50,000 steps, the last look before the hand closed came from 8 mm above the table in the middle case. The hand was 9 mm beside the cube then, and
only a third of the cube was still visible. In 43 of the 160 runs it was less than a tenth. The arm hid the rest.

**What the network gets.** The same picture as now, and one more thing in it:

| | |
|---|---|
| What | The table under the hand, once more, from straight above |
| Where | The lower left corner, 96x96 of the 320x240 pixels. No cube ever comes there (they end 3 pixels above it), and the drawn hand hardly ever |
| How large | One pixel is 1 mm of the table, so it shows 9.6 cm. A cube is 25 pixels wide, and not 10. That is about as fine as the camera's own picture, so more would only blur it |
| What is in the middle | The place between the fingers. A cube that isn't in the middle is just as far from the hand |
| Which way | Turned with the hand. A cube that isn't straight is turned just as wrongly |
| What is exact | The plane half a cube above the table, as in the rest of the picture |
| What the arm hides | It is shown **as it was last seen.** What was never seen gets the table's colour |

**Why it remembers.** Without that, it would be empty just when it is needed. Remembering changed nothing before, but that was a network that had never learned from such pictures, and the cube was 10 pixels wide. Now the examples would have it from the start. Only the glass remembers. The rest of the picture stays as it is, so
it still shows what is really visible, and only one thing changes at a time. When the hand closes, everything is forgotten until it opens again, because the cube may move then.

**What we aren't sure of.** The network has to say where the hand should go in the directions of the table, and not in those of the hand. With a glass that is turned with the hand, it has to turn the one into the other. If the glass kept the table's directions, it wouldn't have to. So we measure both. Whichever tells more goes into the code, and
if they are equally good (within 0.5 mm and 1 degree in 9 of 10), it is the one that is turned with the hand.

### How much could it show at best?

We take the scenes and the camera places of the 600 examples, and put each arm's open hand near the red cube: up to 2.5 cm beside it in any direction, and turned wrongly by up to 45 degrees. First it looks from its home, then from 15 cm above the table, then from 7 cm, and then from where it closes. No skill runs, and no examples are made. A small network
learns from 552 of the scenes how far the cube is from the hand and how it is turned. It is judged with the other 48, at 7 cm and where the hand closes. It learns five times, each time from something else:

1. the piece around the hand of the picture as it is now, enlarged to the same size
2. the same piece, but with what was last seen in the hidden places
3. the glass without its memory
4. the glass as described above
5. the glass with the table's directions

**What would make it worth new examples,** where the hand closes, for the better of 4 and 5:

| Result | Answer |
|---|---|
| Place at most 3 mm off, and 6 mm in 9 of 10. Turn at most 5 degrees off, and 10 in 9 of 10. And in 9 of 10, the place in the picture as it is now (1) is at least twice as far off | **Yes.** The glass shows what is missing now |
| All of that, but the present picture with a memory (2) is as good, within 1 mm in 9 of 10 | The **memory** is worth new examples, and the glass isn't |
| Anything else | **No** |

*Added when the first of the five was known, and none of the other four:* from the picture as it is now, the place is read to 5.3 mm where the hand closes, and to 17.7 mm in 9 of 10. The table above stays the measure for a clear yes. Below it there is now a **perhaps**: with a glass whose place is wrong by less than 8 mm in 9 of 10, new examples
may still be worth it, and the owner of this project decides. With 8 mm or more, they aren't.

*Added when 1, 4 and 5 were known, and neither 2 nor the glass without its memory:* if the present picture with a memory (2) is as good as the better glass, where the hand closes, the memory alone is taken. As good means that the place is worse by at most 0.5 mm in the middle case and by at most 1 mm in 9 of 10. It would be less to build into ropaca,
and nothing new to understand.

**What came out: the memory is what helps, and not the glass.** Where the hand closes, in 96 moments that it hadn't learned from:

| From | Place (9 of 10) | Turn (9 of 10) |
|---|---|---|
| 1. The picture as it is now | 5.3 mm (17.7) | 4.8 degrees (32) |
| 2. The same with a memory | 3.4 mm (6.3) | 1.6 degrees (4.6) |
| 3. The glass without its memory | 4.5 mm (13.0) | 1.6 degrees (25) |
| 5. The glass, in the table's directions | 3.2 mm (6.2) | 0.7 degrees (1.7) |

The glass turned with the hand (4) was worse than in the table's directions. So this isn't a clear yes, but a "perhaps", and by the rule above the memory alone would be taken. No network has learned with either, and the code of the glass isn't kept.

**A yes only says that it could help.** The eye always knew where the cube is, to 2.5 and 3.1 mm, and the network still put the hand 1 cm beside it.

### What new examples need as well

In the present examples, the hand is hardly ever wrong in the last centimetres. Below 2 cm, it is more than 8 mm beside the cube in only 4% of the pictures, and hardly ever turned wrongly by more than 8 degrees. The pushes that take the arm off its way end 0.6 seconds before the hand closes. So a network would see a glass with a straight cube in the
middle nearly every time, and couldn't learn what to do about any other. New examples need small pushes to the very end, or the glass teaches nothing. Whether `pick-cube` still gets the cube then has to be tried first, with a few runs.

### How we would judge the new network

With the rules for the versions: 40 scenes for each of the four training arms, seeds from 2,000,000, usual camera. After 20,000 steps, it is compared with the version after 20,000 steps of the first or the second training, whichever has more successes, in the same scenes.

| SO-101, 40 scenes | Other three arms, 120 scenes | Answer |
|---|---|---|
| More work with the glass, and `p` below 0.05 | lose at most 6 on balance | **It clearly helps.** The training goes on |
| More work with the glass, and `p` below 0.05 | lose more than 6 | It helps one arm and harms the others |
| Anything else | anything | **It doesn't clearly help.** The training ends there |

`p` is the same sign test as for the memory. The final test doesn't wait for any of this, and nothing in it changes.

### What it would cost

On this Mac, one thing at a time:

| | Time | Disk |
|---|---|---|
| Examples, 600 | about 3 hours, or 1 h 45 min as two halves at the same time | about 45 MB |
| Eye, 15 rounds | 1 h 15 min, and 25 min for 5 more | 2.5 GB while it learns |
| Training, for each 10,000 steps | 1 h to 1 h 20 min | 0.6 GB for each version that is kept |
| Test of one version, 160 scenes | about 30 min | |

## 9. Do it yourself

`train.sh` does the whole training: first the eye, then the network.

```bash
python experiments/any-picture/examples.py DATA --arms so101 rx200 wx250s panda
experiments/any-picture/train.sh DATA OUTPUT
python experiments/any-picture/try_picture.py so101 --model OUTPUT/trained/checkpoints/010000/pretrained_model --trials 40 --seed 2000000 --save FILE
```

All three need the environment with LeRobot 0.7.1. The last one is one test, of one version with one arm. It refuses to run the Gen3 lite with the seeds that are for choosing a version.
