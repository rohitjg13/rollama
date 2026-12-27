# First test on a real homemade arm

For an arm with hobby servos on an ESP32 board. **Everything that ropaca does with such an arm is untested on hardware.** It passes
its tests against a simulated board that runs the same program as the real one. That can't show what a real servo, a real
power supply or a real person does, so this list goes in small steps, and each one only trusts what the ones before it have
shown.

Do them in this order. If something isn't as described, stop there, switch the servos' power off, and
[tell us](https://github.com/rohitjg13/ropaca/issues) what happened. Don't go on to the next step. Read
[SAFETY.md](../SAFETY.md) first. It takes about three hours, and it is easier with two people. If you are under 18, do it
together with an adult. You need:

- the parts of an arm with 4, 5 or 6 joints and a gripper with two fingers. It is easiest if they aren't screwed onto the servos yet
- the electronics, connected as in [the wiring guide](wiring.md)
- **a switch that cuts the power of its servos, which you can reach without reaching over the arm**
- a table to clamp it to, and nothing breakable within half a metre of it
- a ruler, an empty sheet of A4 or Letter paper, tape, and a rolled towel for the arm to lean on

**What is different from an arm with smart servos:** a hobby servo never says where it is. When it is switched on, it turns to
where it was told to be, with full force, from wherever it was. And it never says that something holds it back. It only
gets hot. So your hands stay away from this arm whenever its servos have power, and you have to watch it all the time. Put the
computer and the switch a step away from it, where you see the arm from the side.

## 1. The board alone

The servos' power stays **off** in this step. Plug the ESP32 into the computer.

```bash
uv tool install "ropaca[camera,flash] @ git+https://github.com/rohitjg13/ropaca"
ropaca flash
```

- [ ] It says which port it uses and what it is about to replace, and asks.
- [ ] At the end, it says that the board answers, and with which version.

## 2. The first servo

Take **one** servo with nothing screwed onto it, so that it can turn freely. Plug it in where the base belongs, and
unplug all others. Switch the servos' power on.

- [ ] The servo doesn't move, and you can turn it by hand. The board only switches it on when ropaca tells it to.

```bash
ropaca setup
```

Choose the homemade arm. Answer the questions as for the whole arm, up to `go`. If it isn't built yet, give the lengths that you
have planned. You can change them the next time. Then keep your fingers away.

- [ ] It names each servo before it switches it on. Yours turns to the middle of its travel once, and holds.
- [ ] When it asks you to watch the base, your servo turns a little one way, a little the other way, and back.
- [ ] **The switch makes it limp.** Switch it off, and turn the servo a little by hand.
- [ ] **Take your fingers away and switch it on again: the servo jumps back at once, without a warning.** The board doesn't notice that the power was off, and
      goes on asking for the old position. A whole arm would do that with all its servos together. So before you switch the
      power on again, unplug the USB cable once, or run `ropaca stop --release` if the arm is set up already.

Now stop ropaca with Ctrl+C, and start `ropaca setup` again.

- [ ] Before it asks for `go`, it says that it switches all servos off. After you press Enter, the servo is limp.

Go on until the servo holds itself again. Then pull out the USB cable.

- [ ] The servo goes limp, because its board has no power any more. A few kinds hold themselves anyway. ropaca says that the connection
      broke off.

## 3. All servos in the middle

Every part has to go onto its servo while that is in the middle of its travel, or else the joint can only turn one way.

1. Switch the power off. Take the parts off all servos, and plug all servos in.
2. Switch the power on, and run `ropaca setup` up to `go`. Each servo turns to its middle.
3. When it says that the servos hold the arm, end it with Ctrl+C.
4. **Switch the power off**, and unplug the USB cable. Never screw anything onto a servo that has power.
5. Screw the parts on so that the arm stands straight up, with the gripper half open. Only the hand leans forward, by 30 to 45
   degrees, because it has to be able to point straight down later. Don't turn the servos while you do that.

- [ ] The arm stands straight up, and each joint can turn both ways from there.

## 4. Setting up the whole arm

- [ ] The arm is clamped down, and no cable can get caught when a joint turns.
- [ ] A rolled towel lies where the arm would fall.

Plug the USB cable in again, and switch the servos' power on.

```bash
ropaca setup
```

- [ ] When it says that the servos hold the arm, you can pull the towel out from the side, without touching the arm.
- [ ] Each servo moves the part that you say it moves, and nothing else.
- [ ] A tap on an arrow key turns a joint by about half a degree. Holding it turns the joint slowly, and it stops when you let go.
- [ ] No servo hums while it stands still at an end that you have chosen. If one does, do that joint again, and stop earlier.
- [ ] The space bar stops everything while the arm moves by itself.
- [ ] The arm is limp when it is time to lay the sheet of paper in front of it. Only then, your hands may go there.
- [ ] You can see from a step away whether the fingertips touch the corners. The camera of a phone helps, zoomed in.
- [ ] In the check with the sheet of paper, the fingertips are at most 8 mm off. Hobby servos aren't exact: a few millimetres
      are normal.
- [ ] Touch each servo with a finger after you switched the power off. Warm is fine. Too hot to hold means that the arm is too
      heavy for it, or that it pushes against something.

If you have to stop, what you measured is kept, and the next `ropaca setup` asks whether it is still right.

```bash
ropaca doctor
ropaca control --sim
```

- [ ] Every line of the first one is ok.
- [ ] The second one shows an arm that looks about like yours. Remember its home pose, because you will have to bring the real
      arm there.

## 5. Moving it, and stopping it

Everything here is at a quarter of the arm's speed.

```bash
ropaca control
```

It says when to bring the arm into its home pose, and when to switch the power on. Lean the arm on the towel if it doesn't stay there
by itself.

- [ ] The servos switch on one after another. None of them jumps by more than a few degrees.
- [ ] Each joint and the gripper move the same way as in the simulation. Compare them one by one.
- [ ] `h` moves the arm home, slowly.

Then stop it on its way. Turn the shoulder with the arrow keys first, press `h`, and stop the arm before it is home.
After each of the first four, start `ropaca control` again. It asks whether the arm still holds itself. Say yes, and nothing may jump.

- [ ] The space bar stops it at once.
- [ ] Ctrl+C does too.
- [ ] Closing the terminal window does too.
- [ ] `ropaca stop` in a second terminal does too.
- [ ] The arm doesn't fall at the moment when `ropaca control` starts. If it does, your board restarts whenever a program begins to talk to
      it. That is no fault, but tell us, and have the towel under the arm before you start anything.

The next three make the arm limp. **Push the towel under it first**, from the side.

- [ ] `ropaca stop --release`. Then start `ropaca control` again: it tells you to bring the arm into its home pose.
- [ ] Pulling out the USB cable while the arm holds itself. Expect it to fall, because the board has no power any more.
- [ ] **The power switch.** Run `ropaca stop --release` before you switch it on again, and nothing jumps.

## 6. `wave`

```bash
ropaca run wave --sim
ropaca run wave
```

- [ ] The first run goes at a quarter of the speed and looks like the simulation.

**The second one is up to four times as fast.** Watch it once from start to end, with a hand at the switch:

```bash
ropaca run wave
```

- [ ] Nothing shakes or swings over, and the ESP32 doesn't restart. If ropaca says that the board has started anew, the power
      supply is too weak, or the grounds aren't connected well.
- [ ] `ropaca logs` lists both as real, with estimated positions.

## 7. Holding something

A hobby gripper pushes with full force for as long as it can't close, and its servo gets hot. So keep this short.

- [ ] In `ropaca control`, close the gripper on a light cube of 2 to 3 cm, and hold it for ten seconds. Open it again. The gripper's
      servo is warm at most.

`ropaca run pick-cube` finds the cube by itself. For that it needs a camera, and `ropaca calibrate` finds out where the camera stands.

## What to send us

```bash
ropaca doctor --json
ropaca logs --json --count 100 > runs.json
```

The first output and the file, with this list and what wasn't as described. Look at them before you send them: they contain the
name of your serial port and folder names. Tell us also which servos and which power supply you have.

These are the things that we can't know without a real arm:

- how far each servo jumps when it is switched on
- whether the arm falls when a program starts, because the board restarts then
- how exact the arm is after setting it up like this
- whether the servos get too hot while the arm holds itself, and while it holds a cube
- whether a servo at its end hums or gets hot, although the keys stopped it there
- whether the ESP32 keeps running while all servos move at once
