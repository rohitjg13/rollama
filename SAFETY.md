# Safety

**ropaca is not a certified safety system. It can't replace a power switch.**

It can move a real SO-101 and homemade arms with hobby servos, but nobody has tried that yet: **all of it is untested
on hardware.** Read this page before you switch an arm on. The first time, go through the checklist step by step: the one
[for an SO-101](docs/hardware-checklist-so101.md), or the one
[for a homemade arm](docs/hardware-checklist-homemade.md).

## Before the arm moves

- Have a switch in reach that cuts the power to the motors, such as a power strip with a switch or the plug
  itself. Try it. Without power, the arm falls down.
- Keep hands, hair and face out of the arm's reach, also while it stands still. There are three exceptions, and
  ropaca tells you when: you move the arm by hand while its motors are off, you hold it up until it holds
  itself, and you hold it before you let its motors go. Then hold it by the upper arm, never between two parts
  that could close.
- Fix the arm to the table, and clear everything away that it could knock over.
- Stay with it. Never leave a powered arm alone.

## Never

- Never use ropaca around children.
- Never use it on people or animals.
- Never use it where a failure could hurt someone. That includes holding anything sharp, hot, heavy
  or made of glass.

## What ropaca does

- Everything a robot skill asks the arm to do goes through one part of the program that checks it. There is
  no way to switch that part off.
- It limits how far each joint turns, how fast the joints and the hand move, and where the hand may go.
- It refuses movements that would hit the table or the arm itself, as far as the model of the arm
  shows it.
- A real arm only starts from a terminal, after someone has typed `go`. The exception is a robot skill that has
  already worked in at least 14 of 20 real trials on this kind of arm, and once on yours: that one starts at
  once, but still only from a terminal. Typing `go` proves that there is a terminal. It can't prove that a
  person is watching the arm.
- Until a version of a robot skill has worked once on your arm, it gets at most a quarter of the arm's speed, and
  so does its gripper. After you set the arm up or calibrate a camera again, that starts anew. It also does
  if ropaca takes over a new place of a camera that was moved.
- When a robot skill crashes, hangs or takes too long, ropaca ends the run. The arm goes home slowly, as after
  every run. If its movement was the problem, it stands still where it is.

## How to stop it

- **The power switch** always works. In doubt, use that.
- The space bar, Ctrl+C, Ctrl+Z, or closing the terminal.
- `ropaca stop` in another terminal.

**If the arm doesn't stop at once, switch off its power.** Don't try another key first.

After all of these but the power switch, the arm still has power and holds its position. `ropaca stop --release`
stops it, waits until you hold it or something soft lies under it, and then makes it limp.

**With hobby servos, run `ropaca stop --release` before you switch their power on again.** Their board doesn't notice
that the power was off, and asks for the old positions all the time. So all joints would jump back at once, without a
warning.

## What it can't do

- **It doesn't know what is around the arm.** It knows the arm and the table. It doesn't see your hand, a
  cup or the edge of a shelf, and it doesn't count what the gripper holds as part of the arm.
- **It notices late that the arm is pushing against something.** With motors that report their position,
  it stops after about half a second. With hobby servos it never notices.
- **While you set up a homemade arm, it knows even less.** Until all joints are measured, it only keeps every
  movement slow. It can't notice that the arm is about to hit the table or itself.
- **It trusts the profile.** If a file says that a joint may turn further than it really can, ropaca
  will try.
- **It can't stop an arm that no longer listens.** If the computer freezes or falls asleep, the cable comes
  out or a motor fails, only the power switch helps.
- **In ROS, others can move the arm too.** ROS has no login, so every program in the same network can send commands
  to it, and those never pass ropaca's checks. ropaca also can't switch off the motors of such an arm.
- **`ropaca ros --allow-moves` lets every program in the same ROS network move your arm**, also from other computers. ropaca checks
  each movement, but it can't know who asked for it, or whether someone stands next to the arm.
- **It can't see what another program did to the arm.** Each servo keeps limits of its own, and jumps back
  inside them when it is switched on. If they aren't the ones that `ropaca setup` gave it, ropaca refuses to
  start, and you have to set the arm up again.
- **A stopped arm may still fall.** Without power, most hobby arms go limp and drop what they hold. The board of a
  homemade arm gets its own power from the USB cable, so the arm also falls if that comes out. Some boards restart
  whenever a program begins to talk to them, and the arm may fall then too. Never have your hands under it.
- **A hobby servo can jump.** It doesn't say where it is, so when it is switched on, it may turn to a new
  position with full force. Put the arm near its home pose by hand first. ropaca switches on one servo at a time
  and names it two seconds before. The space bar and Ctrl+C work between them too.

## Robot skills are programs

A robot skill can do anything that you can do on your computer. It runs in a process of its own, which keeps
a mistake in it from taking the arm down, but that is no protection against bad intentions. One that is
written to do harm could send commands to an arm by itself, past every check on this page. Only run robot
skills from people you trust. That is also what `ropaca pull` asks you. It checks that you get the files that are in the
list, but nobody has checked what they do.

Installed robot skills by others don't get environment variables with a name like `TOKEN`, `KEY`, `SECRET` or `PASSWORD`. That
only prevents accidents. They can still read your files.

## Report a harmful robot skill

If a shared robot skill does harm, such as reading your files, or moving an arm so that it could hurt someone:

1. Stop using it: `ropaca rm author/skill`.
2. [Open an issue](https://github.com/rohitjg13/ropaca/issues/new) with its name, its version and what it does. Everyone can read that, so leave out
   passwords and private files.

If you are right, the version goes on
[a list](registry/revoked.yaml) of what ropaca refuses to install and to run, with the reason. On computers that already have
it, this can take a day to arrive, and it never arrives without a connection.

Found a way to get an unsafe movement past the checks? Please [tell us in private](SECURITY.md#report-a-problem).
