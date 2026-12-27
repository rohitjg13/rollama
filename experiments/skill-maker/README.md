# Can a coding agent write robot skills with this SDK?

We would like to offer `ropaca-skill-maker`: an agent skill that writes robot skills for people who can't
program. Before we build it, this experiment decides whether it can work.

A coding agent that has never seen ropaca gets the page [Write a robot skill](../../docs/write-a-skill.md), the
[units and frames](../../docs/conventions.md), and one sentence for each task:

| Task | The sentence |
|---|---|
| `push-into-square` | Push the red cube into the marked square. |
| `stack-red-on-blue` | Put the red cube on top of the blue cube. |
| `sort-by-colour` | Move red cubes to the left and blue cubes to the right. |
| `line-up` | Line up three cubes in a row. |
| `touch-in-order` | Touch the red, green and blue cubes in that order. |

It also gets the facts that a user would know. All cubes are 25 mm wide. The square is 10 cm wide, and its
middle is 20 cm in front of the arm and 10 cm to the left. It isn't painted on the simulated table, because
a scene can't do that yet. Left is where y is above 0. In a row, neighbours are at most 12 cm apart.

## Rules

- The scenes and the judge were written and tested first, and don't change after the agent has started.
- The agent writes one `skill.py` for each task. Nobody else edits it or gives hints. The agent may run the
  simulation as often as it likes.
- It doesn't get to see the code of ropaca, the built-in robot skills or the judge.
- Then each robot skill runs 100 times on the simulated SO-101, with camera images, in scenes that are drawn only
  after the agent has finished.
- **Go** if at least 3 of the 5 work in at least 80 of 100 trials. All five results are published here.

## The judge

`judge.py` looks at where the cubes really are, half a second after the robot skill says that it has finished. The first
answer is final, so a robot skill can't ask again until it works.

- **Push:** the cube lies on the table, and all of it is in the square. How it got there doesn't matter.
- **Stack:** red rests on blue, blue is on the table, and the arm has let go.
- **Sort:** two red and two blue cubes lie on the table, all of each on its own side, and the arm has let go.
- **Line up:** the middle cube is at most 1 cm off the line through the other two, all lie on the table, and the arm
  has let go.
- **Touch:** the first touch of each cube, by any part of the arm, comes in that order.

```bash
uv run experiments/skill-maker/judge.py push-into-square --trials 100
```

## Results

**Go.** 27 December 2026, simulated SO-101, camera images, ropaca at commit `2925cd1`. Untested on hardware.

| Task | Worked | First seed |
|---|---|---|
| `push-into-square` | 100 of 100 | 182636072 |
| `stack-red-on-blue` | 100 of 100 | 114066002 |
| `sort-by-colour` | 100 of 100 | 219412905 |
| `touch-in-order` | 100 of 100 | 797921287 |
| `line-up` | 99 of 100 | 754962341 |

The one failure: the robot skill didn't see the green cube any more, and said so. The `skill.py` files are here exactly
as the agent left them. While it wrote them, it ran 41 tests with about 3,200 scenes. Its own last test of `sort-by-colour`
gave 199 of 200, so that one isn't perfect either.

What these numbers don't show:

- **It was one agent and one attempt.** Another one may do worse.
- **The tasks came with scenes and a judge that work.** A user's own idea has neither, and writing a good check is a
  large part of the work.
- **`push-into-square` doesn't push.** It carries the cube, because the judge only looks at where the cube ends up. Who
  wants the cube pushed has to say so.
- **Simulated cubes are easy.** They all have the same size, bright colours and known friction.

## What the SDK lacks

The four longer robot skills share about 100 lines that aren't about their task. They make up for this:

1. **There is no step for putting something down.** Nothing says where a thing sits in the hand once the fingers are
   closed. The agent measured it: 12 mm beside the middle.
2. **`can_reach` and the movements disagree.** It says yes to poses where the hand would hit something, and no to a pose
   that `move_above` reaches by tilting.
3. **Things slip while they are carried.** In one test the cube fell out on 4 of 233 ways.
4. **Touching cubes of one colour can't be told apart,** and then none of them is found.
5. **The guide leaves out** the codes that `ctx.fail` takes, the fields of `Target` and `Grasp`, how high `move_above` stays,
   and what the number in `gripper.set` means.
6. **Logs don't say where things ended up,** and there is no way to get a picture of a run.

To repeat a result, use its first seed:

```bash
uv run experiments/skill-maker/judge.py line-up --trials 100 --seed 754962341
```
