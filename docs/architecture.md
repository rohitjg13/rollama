# Architecture

For contributors. You don't need this page to use ropaca.

It describes the whole design, and only part of that exists:

| Part | Today |
|---|---|
| Robot skill and profile files, and the checks on them | Built |
| The worker process, its messages and the SDK | Built |
| Simulated arms, cameras and the live view | Built |
| Kinematics and smooth movements | Built |
| Finding coloured objects in a camera image | Built |
| Safety layer | Built |
| Runtime, which runs a robot skill and records what happens | Built |
| `run`, `check`, `list`, `test`, `logs`, `replay`, `demo` | Built |
| `setup`, `calibrate`, `control`, `stop`, `doctor`, and runs on arms with smart servos | Built, untested on hardware |
| Homemade arms: `flash`, the firmware, the driver, and a `setup` that draws the arm | Built, untested on hardware |
| `profile`, to share the description of an arm | Built |
| Running learned robot skills | Built, but no trained one exists yet. Untested on hardware |
| The plugin for LeRobot's own programs | Built, untested on hardware |
| The list of shared robot skills, `search`, `pull`, `update` and `rm` | Built, and tried with the first robot skill in the list, which is ours |
| Recording examples and training on them | Built. Recording has only been tried in simulation, and training only for a few steps. Untested on hardware |
| `skill validate`, `publish`, `withdraw`, `submit`, and the checks on pull requests to the list | Built. `publish` and the checks have worked once for real, with a robot skill that is a program. The rest was only tried with programs that play GitHub and Hugging Face |

## The core rule

A robot skill never mentions pins, motors or boards. A profile never mentions tasks. The runtime between
them translates. A design that breaks this is rejected, even as a shortcut, because it is what lets one
robot skill run on arms its author has never seen.

## Two processes

```
 ropaca command
     |
 runtime   trusted. Owns the arm, the cameras and the simulator. Never runs a skill's code.
     |     matcher, perception, kinematics, safety layer, backend, recorder
     |
     |     small JSON messages over the worker's own pipes; images through a shared memory map
     |
 worker    untrusted. One per run, in the skill's own environment.
           a coded skill using the SDK, or a learned policy through LeRobot
```

The worker can only ask. `ctx.arm.move_to(...)` in a robot skill is a request, and the runtime decides what
the arm does. A coded one asks for places of the hand, never for joint angles. Only a learned policy may do
that, as described below. Two processes give us three things:

- A robot skill that crashes or freezes can't take the safety layer with it.
- Two robot skills can need conflicting versions of the same package.
- PyTorch stays out of the runtime, so the base install stays small.

**This is not a security sandbox.** A robot skill's code still runs with the user's permissions. It can read
their files. That is why the registry has pinned hashes, a question before anything is installed and a
revocation list.

Messages have a version number and a type, and are validated on arrival. Pickle is never used, since
unpickling a message runs whatever code its sender chose.

A robot skill's simulated scene is described by the robot skill too, so `scene.py` runs in the worker. It
returns a list of objects as data, and the runtime builds the scene.

## Learned robot skills

A policy gets pictures and a few numbers, and answers with numbers. They are joint angles, but the messages say
neither which joints nor in which units. That is in the skill's manifest, and `adapter.py` in the runtime
translates. The policy never hears of pins, motors, boards, limits or the arm's name, and the runtime refuses such
numbers from a coded robot skill. They only mean something on the kind of arm that the policy was trained on, so
the matcher refuses all others.

A policy can also know only the hand, with `space: ee` in its manifest. Then it says where the hand should go, and never sees the
arm in its pictures. Such a robot skill also runs on arms that it has never learned on, if someone has tested it there.
[The decisions](decisions.md) say how, at the end. Untested on hardware.

LeRobot runs the policy, in an environment of its own that ropaca makes when it is first needed. The worker there
uses the same files of ropaca as the runtime. It loads the model before the motors are switched on.
A policy can't say that it is done, so the manifest says how long it runs. Then the arm comes to rest, and ropaca
judges the result as it does for a coded robot skill.

The arm stands still while the policy thinks. So before the motors are switched on, ropaca times five predictions,
and compares the slowest with how long the arm moves before the next one. It warns above 25%, and refuses above
100%. A simulation stands still too while the policy thinks, so its results don't contain this delay. ropaca says
so beside them, and refuses nothing there. `--device` chooses between `cuda`, `mps` and `cpu`.

A model only knows what its pictures looked like in training. `trained_on.reference_images` in the manifest can name
one for each camera. Before the first question on a real arm, the browser then shows it, mixed half and half with
what the camera sees now, so that people can put things where they were. This is untested on hardware.

It also works the other way round. With the package in `lerobot_robot_ropaca/`, LeRobot's own programs use an arm of
ropaca's as `--robot.type=ropaca`. LeRobot is in charge there, and there is no worker. But its numbers go through the same
`adapter.py` and the same safety layer, and a person has to agree before a real arm moves. It has a `pyproject.toml` of its
own, for people who install it themselves. Its code is also in ropaca's package, where nothing imports it.

`ropaca record` and `ropaca finetune` start LeRobot's own `lerobot-record` and `lerobot-train`, in the same environment
that runs policies, with a few more packages (`src/ropaca/training.txt`). ropaca lends them its own files and the plugin
in a temporary folder, so that both are always of the same version. It switches off every upload that LeRobot makes by
default, and the programs can't reach Hugging Face. After a training, ropaca writes the manifest of the new robot skill.
What it says about the training comes from the examples themselves. See [the guide](learned-skills.md).

## Shared robot skills

`registry/` holds one small file for each version of a robot skill, and `scripts/make_index.py` combines them into one JSON
file, the index. The files are described in [its README](../registry/README.md). The rules for them are in
`schemas/registry.py` and `registry.py`, for the commands, the checks on new entries and the website.

An entry has where a robot skill is, the hash of its files, and a copy of its `skill.yaml`. The index keeps that copy as it is, and only asks for
what people see first, such as a description. The skill schema reads the rest when someone compares it with an arm. So a robot skill with
fields from the future needs a newer ropaca, and doesn't break the list for an older one.

`ropaca pull` works in this order. If any step fails, nothing has changed:

1. Download the index if it is newer than the last copy. Without a connection, use that copy and say so.
2. Refuse revoked and withdrawn versions, those that need a newer ropaca, and an author whose name now belongs to another GitHub account.
3. Show who made it, what it may do, and that it has no results from real arms. Ask.
4. Download the archive of exactly that commit, never more than the index says.
5. While it is only bytes in memory, refuse links, paths that lead elsewhere, names that differ between systems,
   compiled Python, pickles, and too many or too large files. Then compare the hash of all files.
6. Write the files to a new folder. Check that `skill.yaml` is the same as the manifest in the index. No code is run.
7. Rename the folder to its hash, and last, write the small file in `skills/` that makes it an installed skill.

Each time an installed robot skill is used, ropaca compares its files with the hash and looks at the revocation list.
`run` and `test` get a new copy of that list once a day, and go on without it after three seconds. So **a revocation can take a day
to arrive, and never arrives without a connection.** An installed robot skill keeps its author's name everywhere, also in the
records of runs, so that it can't pass for a built-in one or use its results.

`ropaca publish` works in this order. Up to the question it only looks, and all of it can be done again after a failure:

1. Check the folder, with the rules in `vetting.py`, and run the robot skill in simulation.
2. Ask `gh` who is signed in, and get a new copy of the list.
3. Compare the folder with the author's repository. Show each file that changes and where it goes. Ask.
4. Upload the weights of a neural network with `hf`, and write the commit that Hugging Face gives them into the `skill.yaml` that goes online.
5. Make the repository if there is none, and push one commit.
6. Download GitHub's archive of that commit. If its files are the same, make the hash from it.
7. Put the entry and a new `index.json` on a branch in the author's own copy of ropaca's repository, and open a pull request.

`ropaca withdraw` and `ropaca submit` use steps 2, 3 and 7. ropaca never sees a token, because `gh` and `hf` do all that needs one.

A pull request that changes `registry/` starts `.github/workflows/registry.yml`. It may only read, and has no secrets. The rules are in
`scripts/check_registry.py`, taken from the main branch and not from the pull request. First they look at everything as data: who sends it, whether
the commit is really in a branch of that repository (GitHub also shows commits there that only a copy has), the hash, and the rules in `vetting.py`. Then
`ropaca skill validate` runs each new version as a user without a network and without write access. What only a person can
decide fails too, and says so. A pull request can also change the workflow itself. So a maintainer has to look at the list of
changed files before merging, and nothing is merged automatically.

## One path to a motor

```
 skill's request  -> kinematics -> trajectory -> SAFETY LAYER -> backend -> arm
 policy's numbers -> adapter ------------------^
 LeRobot's action -> adapter ------------------^
```

Every command takes this path, including manual control, calibration, replay and tests. A backend is
only ever handed to the safety layer, and there is no option to skip it. The layer clamps position,
speed, acceleration and tool speed, keeps the arm inside its workspace and off the table and itself,
and makes up for the sag of an arm that hangs below its command. What the motors are told keeps the same limits with that
correction. It stops on invalid numbers, sudden jumps, lost communication, stale images and a crashed worker.

## One tick, two clocks

All control happens in one function, the tick: read the state, interpolate, check safety, send. It
covers 20 ms. Only its caller changes:

- **Real time** (a real arm): a thread calls it 50 times a second. It keeps going while the robot skill
  thinks, and holds position when nothing new arrives.
- **Lockstep** (simulations): ticks run only while a robot skill waits for a movement, as fast as the
  computer allows. No clock is involved, so the same seed gives exactly the same run.

Tests therefore exercise the code that drives real arms, not a copy of it.

## What each file is for

| File | Describes | Shared |
|---|---|---|
| `skill.yaml` | What a robot skill needs and which options it takes | Yes |
| Profile | A type of arm: geometry, joints, gripper, limits | Yes |
| Calibration | One particular arm: offsets and camera positions | No |
| Local config | This computer: serial port, camera number | No |

The matcher compares the first two before anything moves. Reach is worked out by solving the arm's joint
angles over the robot skill's whole working region, not by comparing one number, because an arm that can
touch a point often can't grasp straight down there. Test results belong to an arm model and major profile
version, never to one person's calibration.

## Backends

A backend connects, enables, reads, writes targets, stops and disconnects. There are four: the
simulator, a serial bus of smart servos, our own [firmware](firmware.md) for hobby servos, and arms that run in
[ROS 2](../ros/README.md). The servos are tested against fake arms that delay, drop and corrupt messages, and
the last one with real ROS controllers whose motors are only played. Only the simulator has been tried for real:
all others are untested on hardware. All of them have to pass the same tests, in `tests/test_backends.py`.

Simulated and real arms share everything above the backend, including the vision code. Robot skills see
rendered camera images, not the simulator's own knowledge of where things are.

## Where things live

`src/ropaca/` holds the code, `skills/` the built-in robot skills, `profiles/` the built-in arms, `website/`
the site, `deploy/` its server scripts, `firmware/` the program for the ESP32 and `ros/` the
[bridge to ROS 2](../ros/README.md) and `lerobot_robot_ropaca/` the [plugin for LeRobot](../lerobot_robot_ropaca/README.md). `registry/` is the list of shared robot skills. Choices worth explaining are in [decisions.md](decisions.md). Units and
frames are in [conventions.md](conventions.md).
