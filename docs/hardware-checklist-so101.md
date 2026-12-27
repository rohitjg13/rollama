# First test on a real SO-101

**Everything that ropaca does with a real arm is untested on hardware.** It passes its tests against a fake
arm that we wrote from the maker's documents. A fake arm can't show what we misunderstood, so this list goes
in small steps, and each one only trusts what the ones before it have shown.

Do them in this order. If something isn't as described, stop there, switch the power off, and
[tell us](https://github.com/rohitjg13/ropaca/issues) what happened. Don't go on to the next step. Read
[SAFETY.md](../SAFETY.md) first. It takes about two hours, and you need:

- a follower arm, built, with its power supply and USB cable
- **a switch that cuts the power of its motors, which you can reach without reaching over the arm**
- a table to clamp it to, and nothing breakable within half a metre of it
- an empty sheet of A4 or Letter paper, tape and a ruler
- for the last part: a USB camera on a stand, a printer, and cubes of 2 to 3 cm in several colours

## 1. Before the power is on

- [ ] The label or the seller says which voltage the servos are made for, and the power supply fits. Those
      for 7.4 V get 5 V. With 12 V they would be destroyed.
- [ ] The arm is clamped down, and no cable can get caught when a joint turns.
- [ ] You know how to switch it off, and you have tried the switch.

Install ropaca with its part for cameras:

```bash
uv tool install "ropaca[camera] @ git+https://github.com/rohitjg13/ropaca"
ropaca doctor
```

- [ ] It says that no arm is set up.

## 2. Power on, motors off

Switch the power on and plug the USB cable in. The arm must stay limp.

```bash
ropaca setup
```

You move the arm with your hands, and ropaca watches. **No motor may move by itself in this step.**

- [ ] It finds the port, all six servos and a voltage that fits your power supply.
- [ ] The bars follow each joint as you turn it.
- [ ] After you have set the wrist's zero by eye, turn the gripper clockwise as seen from behind the hand. In
      the simulation, the right arrow key does the same with joint 5. Setup can't check this joint by itself.
- [ ] In the check with the sheet of paper, the fingertips are at most a few millimetres off.

If it says that a joint counts backwards, our description of the SO-101 is wrong. We want to hear about that.

```bash
ropaca doctor
```

- [ ] Every line is ok.

## 3. The first movement, and stopping it

Everything here is at a quarter of the arm's speed. Put the arm by hand in about the pose that
`ropaca control --sim` shows at the start, and keep one hand at the switch.

```bash
ropaca control
```

- [ ] After you typed `go`, the arm gets stiff and **doesn't jump**.
- [ ] A short tap on the right arrow key turns the arm a little **to the right**, as seen from behind it, and
      then it stands still.
- [ ] Joints 2 to 5 and the gripper each move the same way as in the simulation. Compare them one by one.
- [ ] A joint stops as soon as you let go of its key.
- [ ] `h` moves it home, slowly.

Now the ways to stop it. Press `h` from somewhere else each time, and stop the arm on its way.

- [ ] The space bar stops it at once, and the arm holds its position.
- [ ] Ctrl+C does too.
- [ ] Closing the terminal window does too.
- [ ] `ropaca stop` in a second terminal does too.
- [ ] `ropaca stop --release` makes it limp. Hold the arm before you try that.
- [ ] **The power switch does.** Hold the arm for this one too.
- [ ] Unplugging the USB cable: the arm stops where it is, and ropaca tells you to switch off the power.

One more, with your hand flat on the arm: gently hold back the shoulder while it turns.

- [ ] After about half a second ropaca gives up, stops, and says which joint is in the wrong place.

## 4. `wave`

```bash
ropaca run wave --sim
ropaca run wave
```

- [ ] The first run goes at a quarter of the speed and looks like the simulation.
- [ ] The second one goes faster, and nothing shakes or swings over.
- [ ] `ropaca logs` lists both as real.

## 5. The camera

Put the camera on its stand, straight ahead of the arm, about half a metre away and as high, looking back
down at the table. Print the sheet and measure the line on it.

```bash
ropaca calibrate --print a4
ropaca calibrate
```

- [ ] The line on the sheet is 100 mm long.
- [ ] The check at the end says how many millimetres the camera is off. Above 10, ropaca refuses.

## 6. Twenty trials of `pick-cube`

```bash
ropaca run pick-cube --object "red cube" --sim
ropaca test pick-cube --object "red cube" --trials 20
```

The computer chooses where the cubes go. Put them where it says, also where that looks difficult. Leave out
a trial only if something was wrong with the trial itself, and never because it failed.

- [ ] It ran 20 trials, and says how many worked.

A bad result is a result. If fewer than 14 work, ropaca calls the robot skill unreliable on this arm, which
is what it should do.

## What to send us

```bash
ropaca doctor --json
ropaca logs --json --count 100 > runs.json
```

The first output and the file, with this list and what wasn't as described. Look at them before you send
them: they contain the name of your serial port and folder names.

These are the things that we can't know without a real arm:

- whether the servos count in the directions that our description says
- whether the hand can hold a cube for a minute without its servo overheating or switching itself off
- how far the arm still moves after a stop at full speed
- whether the servos behind one that has failed still answer
- how many millimetres the arm misses a cube by
