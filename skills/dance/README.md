# dance

Sways, bobs, draws circles in the air and claps with its fingers. Every step begins on a beat.

    ropaca run dance --sim
    ropaca run dance --sim --bpm 120 --bars 16

| Option | Default | |
|---|---|---|
| `--bpm` | 100 | Beats per minute, from 40 to 180 |
| `--bars` | 8 | How long to dance, from 1 to 32. A bar has four beats |

It can't hear music. So count the beats of your song, and start both at the same time by hand.

**Needs:** any arm with at least 3 joints, and room above the table and to both sides. It moves as fast as the arm may go.

**Large and slow arms** can't make a wide step in every beat. The steps begin wide, and get smaller whenever one takes too long. If
that isn't enough, there is one on every second beat, or on every fourth. So the first few bars can have gaps.

## Tested

**ropaca can't tell whether it looks good, or whether it is a dance at all.** All that it checks is that the program ran to its
end. Watch it, and decide for yourself.

In simulation, at 100 beats per minute, it ran to its end every time: 100 times on an SO-101, and 30 times each on a WidowX 250 S, a
ReactorX-200, a Franka Panda, a Kinova Gen3 lite and a Koch low-cost arm. The table is always empty, so all runs on one arm are nearly the same.

We also looked at the recorded movements. Every step began on a beat, but not every beat got a step:

| Arm | Steps in 32 beats | In the end |
|---|---|---|
| SO-101 | 28 | One on every beat |
| ReactorX-200 | 27 | One on every beat |
| WidowX 250 S, Franka Panda, Koch low-cost arm | 16 | One on every second beat |
| Kinova Gen3 lite | 11 | One on every second beat |

**Untested on hardware.** Nobody has tried it on a real arm.
