# ropaca arms in LeRobot

With this plugin, [LeRobot](https://github.com/huggingface/lerobot)'s own programs can move an arm that belongs to ropaca, as
`--robot.type=ropaca`. Every movement goes through ropaca's safety layer. **All of it is untested on hardware.** So far it has only moved
simulated arms, and a fake SO-101 on a serial port.

> **Not for policies and datasets that were made with LeRobot's own SO-101 driver, and the other way round.** The names and units are the same,
> but the zero points aren't. LeRobot counts from the middle of each joint's calibrated range, and ropaca from the zero pose in the arm's
> profile. So the same numbers mean other postures, and the arm would go somewhere else than it should. The robot type in a dataset tells them
> apart: here it begins with `ropaca_`, and ends with `_simulated` if the arm was simulated.

## Install it

For recording and training you don't have to: [`ropaca record` and `ropaca finetune`](../docs/learned-skills.md) bring it along. For
LeRobot's other programs, it needs LeRobot 0.7.1 or a later 0.7, and an environment without `ropaca[camera]`, because the two want different versions of OpenCV. It isn't
on PyPI:

```bash
git clone https://github.com/rohitjg13/ropaca
python3 -m venv lerobot-env && source lerobot-env/bin/activate
pip install ./ropaca ./ropaca/lerobot_robot_ropaca "lerobot[core_scripts]"
```

The arm that you have set up with `ropaca setup` is the one that LeRobot gets. `ropaca doctor` says whether it is ready.

## Use it

Record with an SO-101 leader arm:

```bash
lerobot-record --robot.type=ropaca --robot.follow_from_here=true --robot.speed=0.5 \
  --robot.cameras="{front: {type: opencv, index_or_path: 0, width: 640, height: 480, fps: 30}}" \
  --teleop.type=so101_leader --teleop.port=PORT --teleop.id=leader \
  --dataset.repo_id=local/cubes --dataset.single_task="Pick up the cube" --dataset.push_to_hub=false
```

**LeRobot uploads what you record unless you say `--dataset.push_to_hub=false`.**

Without a leader arm, `--teleop.type=ropaca_keys` moves the arm with the keyboard. It says which keys there are, and they only work while
the terminal is in front.

Run a policy that was trained on such a recording:

```bash
lerobot-rollout --robot.type=ropaca --policy.path=FOLDER --duration=20
```

| Option | Without it | |
|---|---|---|
| `--robot.sim=true` | `false` | Move a simulated arm. Its table is empty |
| `--robot.arm=so101` | the arm that is set up | A built-in arm, one that you have set up, or a folder |
| `--robot.speed=0.5` | `0.25` | The most that the arm gets of its full speed |
| `--robot.fps=30` | `30` | How often the program sends. Give both the same number, at most 50. `lerobot-teleoperate` needs `--fps=50` or less |
| `--robot.follow_from_here=true` | `false` | The first action means "stay where you are", and all others count from there. For a leader arm, whose zero points are others. Not for policies |
| `--robot.cameras=...` | none | LeRobot's cameras, for a real arm. Colour only |
| `--robot.view=true` | `false` | Show a simulated arm in the browser |
| `--robot.shrink=2` | `1` | Record pictures at half their width and height |
| `--robot.pictures=false` | `true` | A simulated arm without its simulated cameras, for computers that can't draw |

Joints are `<joint>.pos`, in degrees from ropaca's own zero points, and `gripper.pos` goes from 0, closed, to 100.

## What to expect

- Before a real arm moves, you have to type `go` in the terminal. No option does that for you.
- `ropaca stop` in another terminal stops the arm, and so does Ctrl+C. The space bar doesn't. LeRobot then ends with an error that says why.
- If a target is too far away for the time that there is, the arm goes there as fast as it may, and the end of the run says how often that was.
- What gets recorded as an action is what the arm was told after that, and not what the leader arm or policy wanted. The safety layer may still
  have held the arm back, for example above the table. Then the recording says something else than what happened.
- If LeRobot stops sending, the arm holds its position. It also does that at the end, with its motors on. When `lerobot-rollout` is done, it
  first moves the arm back to where it began.
- Hobby servos don't say where they are. With such an arm, LeRobot sees and records only what the servos were told.
