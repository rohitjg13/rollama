# Safety

**ropaca is not a certified safety system. It can't replace a power switch.**

So far it only moves simulated arms. Real arms will come later, and this page is for them. Read it
before you switch one on.

## Before the arm moves

- Have a switch in reach that cuts the power to the motors. Try it.
- Keep hands, hair and face out of the arm's reach, also while it stands still.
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
- It stops the arm when a robot skill crashes, hangs or takes too long, and when you press Ctrl+C. If the
  arm hasn't stopped after two seconds, pressing it again ends the program.

## What it can't do

- **It doesn't know what is around the arm.** It knows the arm and the table. It doesn't see your hand, a
  cup or the edge of a shelf, and it doesn't count what the gripper holds as part of the arm.
- **It notices late that the arm is pushing against something.** With motors that report their position,
  it stops after about half a second. With hobby servos it never notices.
- **It trusts the profile.** If a file says that a joint may turn further than it really can, ropaca
  will try.
- **It can't stop an arm that no longer listens.** If the computer freezes or falls asleep, the cable comes
  out or a motor fails, only the power switch helps.
- **A stopped arm may still fall.** Without power, most hobby arms go limp and drop what they hold.
- **A hobby servo can jump.** It doesn't say where it is, so when it is switched on, it may turn to a new
  position with full force.

## Robot skills are programs

A robot skill can do anything that you can do on your computer. It runs in a process of its own, which keeps
a mistake in it from taking the arm down, but that is no protection against bad intentions. One that is
written to do harm could send commands to an arm by itself, past every check on this page. Only run robot
skills from people you trust.

Found a way to get an unsafe movement past the checks? Please
[tell us](https://github.com/rohitjg13/ropaca/issues).
