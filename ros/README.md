# ropaca's bridge to ROS 2

ropaca can move an arm that runs in ROS, and programs in ROS can move an arm that belongs to ropaca. Both are tested with real ROS
programs, MoveIt among them, but with motors that are only played or simulated. **All of it is untested on hardware.**

## Use your ROS arm with ropaca

Your arm needs ros2_control with a `joint_trajectory_controller`, and a gripper with one joint and a controller of its own: another
`joint_trajectory_controller`, or a `parallel_gripper_action_controller`.

Build the bridge in your ROS workspace, and start it next to the arm's own launch file:

```bash
git clone https://github.com/rohitjg13/ropaca
colcon build --packages-up-to ropaca_ros --base-paths ropaca/ros
source install/setup.bash
ros2 run ropaca_ros bridge
```

Then, in another terminal on the same computer, without ROS:

```bash
ropaca setup --arm ros2   # asks ROS how the arm is built, and you for the rest
ropaca control            # moves it with the keyboard, slowly
ropaca run wave
```

- ropaca moves the arm within the limits of its URDF, and slower if you say so. Nothing moves before you have typed `go`.
- If ropaca or the bridge dies, the arm brakes and holds still.
- **Any other program in the same ROS network can move the arm too**, and ropaca can't prevent that. It warns you about those that it
  finds, before the arm moves and also if one joins later.
- ropaca can't switch the motors off. Have the arm's emergency stop in reach.
- Robot skills that have to see need a webcam: `ropaca calibrate front` finds out where it stands. You move the arm with the keys for that, and its
  motors stay on. ropaca can't use a camera that belongs to ROS. If it finds that the camera was moved, it refuses to run them from ROS, and
  `ropaca doctor` asks what to do.
- If the computer is so busy that ROS doesn't say for 0.15 seconds where the arm is, ropaca stops.
- Meshes in a `.dae` file only work if they are just for looks. For collisions, MuJoCo needs STL or OBJ.

## Use your ropaca arm in ROS

Start the bridge as above. Then, in another terminal on the same computer:

```bash
ropaca ros                 # ROS sees where the arm is. ropaca doesn't switch its motors on for that
ropaca ros --allow-moves   # ROS can move it too
```

Add `--sim` for a simulated arm. This appears in ROS until you press Ctrl+C:

| | |
|---|---|
| `/robot_description` | The arm's URDF. Its base link is `ropaca_base`, on the table, and `ropaca_tool` is the point between the fingertips |
| `/joint_states` | Where its joints and its gripper are, 50 times a second |
| `/diagnostics` | Whether these positions are measured, or only what the servos were told, and whether ropaca only simulates the arm |
| `/ropaca_arm/follow_joint_trajectory` | Only with `--allow-moves`: the action that MoveIt and others use to move an arm |
| `/ropaca_arm/run_skill` | Only with `--allow-moves`: runs one of ropaca's robot skills |

- **ROS has no login.** With `--allow-moves`, every program in the same ROS network can move the arm, also from other computers if your
  network lets them. It is off unless you ask for it.
- **Every movement goes through ropaca's safety layer.** Before anything moves, ropaca goes through the whole movement. If the arm would leave its
  limits, hit the table or itself, or go too fast, the action fails, and `error_string` says why and at which second.
- The arm only gets a quarter of its full speed unless you say otherwise, such as `--speed 0.5`. The URDF has the same limit, so planners know it.
- Hobby servos don't say where they are. With such an arm, `/joint_states` is only what it was told, and `error_string` says so after
  every movement, even if it worked.
- ropaca doesn't check tolerances. A goal that asks for some is refused, and so is one that is supposed to begin later.
- The gripper is in `/joint_states`, but ROS can't move it yet.
- Only one arm at a time fits into a ROS network, because both would use the same names.

### Start a robot skill

```bash
ros2 action send_goal --feedback /ropaca_arm/run_skill ropaca_ros_interfaces/action/RunSkill \
  "{skill: pick-cube, params: '{\"object\": \"red cube\"}'}"
```

ropaca makes the same checks as `ropaca run`. If something is wrong, `code` says what, for programs, and `message` for people. Nobody can answer
a question in the middle of a ROS action. So on a real arm, ropaca refuses a robot skill that has never worked there, and tells you the
command to run it yourself once. The arm does one thing at a time: a robot skill, or a movement from ROS.

### Move it with MoveIt

Give the URDF to MoveIt's Setup Assistant (`~/.local/share/ropaca/ros/`, a folder for each arm). For the controller, enter the name `ropaca_arm`, the type
`FollowJointTrajectory` and the action `follow_joint_trajectory`. [try/moveit.py](try/moveit.py) has all of these settings in one place, for an arm of any
shape, and our tests move a homemade arm with it.

MoveIt doesn't know your table. It can plan a movement that goes through it, and then ropaca refuses that one. If you add the table to MoveIt's
scene, it plans around it.

### See it in RViz

RViz also needs to know where each link is. ROS's own program for that works with the URDF that ropaca has written:

```bash
ros2 run robot_state_publisher robot_state_publisher --ros-args \
  -p robot_description:="$(cat ~/.local/share/ropaca/ros/so101/arm.urdf)"
```

The folder `so101` has the name of the arm. `ropaca doctor --config` shows where ropaca keeps its files.

## How it works

ropaca doesn't need ROS and never imports it. The bridge is a node of its own that runs in ROS's Python, and imports nothing from
ropaca. They talk over a socket on the same computer. There are two packages, because ROS makes action types only from CMake
packages:

- `ropaca_ros`, the bridge
- `ropaca_ros_interfaces`, the action `RunSkill`

Both are for ROS 2 Jazzy and Lyrical, and CI builds and tests them in the official containers. `try/start.sh` starts the arm that they are
tested with, and then `ROPACA_ROS=1 uv run pytest tests/test_ros_live.py` moves it. `try/offered.py` and `try/moveit.py` test the other
direction. With `try/start.sh ARM`, ROS's controllers move a simulated arm instead, and in `try/pick.py` ropaca picks up a cube with it. ropaca only
knows that arm from its URDF.

## Who calls whom

The bridge listens on `127.0.0.1`, and ropaca connects to it. The bridge writes the port and a key into `bridge.json` in ropaca's data
folder, which only the same user can read. If the connection ends, the bridge stops what it was doing.

## A message

One line of JSON. `kind` says what it is. A message with a `number` gets an answer with the same number: either the one below, or
`refused` with a `code` for programs and a sentence for people, `why`. Each side counts its own questions. Positions are in radians,
or in metres for a joint that slides. A message with an unknown kind, a missing field or one too many is a fault, and ends the
connection. [messages.json](messages.json) has an example of each kind, and wrong ones. Both sides are tested with them.

First, both say `hello`, with the version of this format (now 1). ropaca's has the key.

### ropaca moves an arm that runs in ROS

| From ropaca | | The answer |
|---|---|---|
| `look` | What is there? | `robot`: the URDF, the joints that say where they are, and the controllers |
| `read` | A file that the URDF names, from the byte `start` on. Only ROS knows where `package://` is | `piece`: a part of it in base64, and whether it is the last |
| `use` | Take these joints and controllers from now on | `done` |
| `where` | Where is the arm? ropaca asks that in every tick | `here`: the positions, their `age`, and `others` |
| `move` | The next step. See below | none |
| `stop` | Send nothing new to the arm | `done`, once the arm stands still |

`robot` also says whether the arm is `simulated`, as far as the bridge can tell. `others` names the other nodes that can move the same arm, because they publish commands for it or have a client for its action. ropaca can't keep them from it, so it warns.

**A `move` always ends at rest.** ropaca sends one in every tick, 50 times a second. Its `path` has postures that are one `tick` apart. The
first is where the arm should be right now, the second is the next step, and the others are how it brakes if nothing follows. If ropaca
or the connection dies, the arm finishes braking and holds still.

The first `step` of a movement is 0, and each `move` has one more. If one comes more than 0.1 seconds too early or too late, the bridge
ignores it and all that follow, until a new movement begins with step 0. Or else, after a hang, everything that waited meanwhile would be
carried out at once, and far too fast. `where` is `refused` then, so ropaca notices it at once.

Everything happens one tick later than asked. So each path reaches the controller before the arm has begun to brake on the one before it.

The bridge gives the controller each path with a first point of its own: where the path before it has the arm at this very moment. Without
that point, ROS's trajectory controller begins each new trajectory where it measured the arm (`interpolate_from_desired_state` is off
unless someone has turned it on). A real arm is always a little behind, so it would lose some speed 50 times a second. The first posture
of a `move` is only used for the first one.

### ROS moves an arm that belongs to ropaca

ropaca sends an `offer` first: the arm's name, URDF and joints, its robot skills, whether ROS may move it (`moves`), whether its positions
are only `estimated`, and whether the arm is `simulated`. The bridge says `done`, and `state` follows again and again. A point of a trajectory can have the speed of
each joint. If none has, ropaca draws a smooth curve through all points.

| From the bridge | | The answers |
|---|---|---|
| `follow` | A whole trajectory. ropaca checks all of it before anything moves | `accepted` or `refused`, and `ended` once the arm stands still |
| `run` | A robot skill with its options | The same, with `progress` in between |
| `cancel` | Stop what has this number | `ended` for that number |
