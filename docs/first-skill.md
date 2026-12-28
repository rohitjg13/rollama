# Your first robot skill in 10 minutes

You will teach a simulated arm to draw a house in one line, without lifting the pen. You need no robot, and it helps
if you have seen a little Python before. If you don't have ropaca yet:

```bash
uv tool install ropaca
```

## Minute 1: an arm that moves

```bash
ropaca skill new draw-a-house
ropaca run ./draw-a-house --sim
```

The first command makes a folder with a robot skill that already runs. The second runs it on a simulated SO-101 and
opens a page where you can watch the arm nod. The `--sim` makes sure that nothing real moves.

## Minute 3: a table and a pen

Open the folder `draw-a-house` in an editor. `scene.py` says what lies on the table in simulation. Replace all of it.
This arm needs no cube. It needs a pen:

```python
"""What lies on the table in simulation. Every run gets a new table."""

from ropaca.sdk import World, scene


@scene
def table(world: World) -> None:
    world.give_pen("blue")
```

The hand now holds a pen that sticks out 4 cm beyond its fingers.

## Minute 5: what the robot does

`skill.py` is the robot skill itself. Replace all of it:

```python
"""What the robot does. Change something, save the file, and run the skill again."""

from ropaca.sdk import Context, Result, skill

# In metres from the middle of the arm's base: how far forward, and how far to its left.
A, B = (0.22, 0.03), (0.22, -0.03)  # the floor
C, D = (0.26, -0.03), (0.26, 0.03)  # where the walls end
ROOF = (0.29, 0)


@skill
def draw_a_house(ctx: Context) -> Result:
    ctx.arm.draw([A, B, C, D, A, C, ROOF, D, B])
    ctx.arm.home()
    return ctx.check_success()
```

There are no motors and no angles in it. You say where the line goes, and ropaca works out how this arm gets the tip of
the pen there. Save both files, and watch:

```bash
ropaca run ./draw-a-house --sim
```

## Minute 7: did it work?

ropaca says "It worked", but so far that only means that your code ran to its end. Let it look at the drawing instead.
In `skill.yaml`, replace the last lines, from `success:` on:

```yaml
success:
  check: lines_drawn
  drawings:
    house:
      - [[220, 30], [220, -30], [260, -30], [260, 30], [220, 30], [260, -30], [290, 0], [260, 30], [220, -30]]
  timeout_s: 60
```

These are the same corners, now in millimetres. ropaca compares them with the ink on the table, and the robot skill has
no say in it. Try it out: take `ROOF` out of the line in `skill.py` and run it again. ropaca should tell you that a part
of the house is missing. Then put the roof back.

## Minute 9: other arms

```bash
ropaca run ./draw-a-house --sim --arm panda
ropaca run ./draw-a-house --sim --arm gen3lite
```

These arms have six and seven joints, and your file is still the same. That is the point of ropaca. Not every arm manages it, though: the
`koch` can't reach that far with a pen, and the `wx250s` leaves out a part of the house. ropaca says so.

One picture is little evidence. This tries it twenty times:

```bash
ropaca test ./draw-a-house --sim --trials 20
```

Nothing is random in this scene, so the twenty are nearly the same. A robot skill that has to find something gets another table each time.

All of this is a simulation. **It says little about a real arm, and nobody has tried your robot skill on one.** A real
pen bends, and a real table isn't perfectly flat.

## What next?

- Draw something else. A star has five corners, and `math.cos` and `math.sin` know where they are.
- Let the arm wave in a pattern instead: `ctx.arm.move_to(Pose(position=(0.2, 0.1, 0.2)))` moves the hand anywhere.
- Begin with a robot skill that somebody else has made: `ropaca skill new my-pick --from pick-cube`.
- Read [what else a robot skill can do](write-a-skill.md): find things, pick them up, stack, push and press.
- If something goes wrong, look at [the usual problems](troubleshooting.md).
- [Share it](share-a-skill.md), so that others can install it with one command.
