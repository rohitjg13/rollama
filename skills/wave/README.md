# wave

Raises the hand, waves it from side to side and goes home. It is the first skill to try on a new arm,
because it stays well above the table and touches nothing.

    rollama run wave --sim
    rollama run wave --sim --times 5 --speed 1

| Option | Default | |
|---|---|---|
| `--times` | 3 | How often to wave, from 1 to 10 |
| `--speed` | 0.7 | From 0.1 (slow) to 1 (as fast as the arm may go) |

**Needs:** any arm with at least 3 joints.

**Tested:** in simulation. Untested on hardware.
