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

Not run yet.
