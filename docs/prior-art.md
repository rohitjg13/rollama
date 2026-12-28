# Prior art

What already exists, and what ropaca tries to add. Checked on 26 December 2026 by reading
documentation and source code, not by running it. This field moves quickly, so please open an issue if
something here is wrong or out of date.

This page compares plans with finished work. The [README](../README.md) says what ropaca can do today.

## What is new, and what isn't

| Idea | Who does it already | What ropaca tries to add |
|---|---|---|
| Homemade arms without writing a driver | [Synthiam ARC](https://synthiam.com/Support/Skills/Servo/Inverse-Kinematic-Arm?id=21839) has a form for each hobby servo, on Windows. [Beam Bots](https://github.com/beam-bots/bb) declares them in Elixir | One YAML file and a guided setup in Python, which also opens LeRobot to that arm |
| Checking whether a robot skill fits a robot | [OpenRAL](https://github.com/OpenRAL/openral), [Inspect Robots](https://github.com/robocurve/inspect-robots), [Roboglot](https://github.com/rokbenko/roboglot), [skillpack](https://github.com/dcharlot-physicalai-bmi/skillpack) and [SkillCrate](https://github.com/megazron/skillcrate-spec) compare things such as joints, control modes and cameras, and give reasons | Geometry: whether this arm can get its hand to the whole working area at the right angle, worked out from its model, besides how wide it opens and what it carries. The check by itself isn't new |
| Versioned robot skills you can install | OpenRAL, and [RoboSkillHub](https://github.com/runtime-si/RoboSkillHub) with coded and learned robot skills and a lock file | A success rate for each arm beside each robot skill, with the number of trials |
| Success measured on real arms | [RoboColosseum](https://robocolosseum.ai/) and [RobotReplica](https://robot-replica.org/) publish real trials | The same kind of numbers, attached to something you can install and run |
| A demo with no robot, GPU or PyTorch | [ROSClaw](https://github.com/ros-claw/rosclaw) reaches with a simulated arm. [phosphobot](https://github.com/phospho-app/phosphobot) simulates an SO-100 that you drive by hand | One command that finishes a task, and that later works on your own arm |

So none of the five is a new idea by itself. What we didn't find is one project that joins them for
someone who built their own arm.

## LeRobot

[LeRobot](https://github.com/huggingface/lerobot) records data, trains policies and runs them, and has
drivers for many arms. ropaca doesn't rebuild any of that. Its learned robot skills are LeRobot policies,
and its recordings use LeRobot's format.

Two things are left to us. LeRobot's [guide for new
hardware](https://huggingface.co/docs/lerobot/integrate_hardware) asks for a Python class, and none of its
drivers that we found controls hobby (PWM) servos. A policy file also doesn't say which joint each number
belongs to or in what unit, so LeRobot can load a policy made for one six-joint arm on another without a
warning. A ropaca robot skill has to state both.

[LeLab](https://github.com/huggingface/leLab) is a graphical app on top of LeRobot for the SO-101. If
you want to train on that arm, start there.

## Coding agents that write robot programs

[`ropaca-skill-maker`](../agent-skills/ropaca-skill-maker/SKILL.md) is an agent skill that writes robot skills for people who can't program. An
[experiment](../experiments/skill-maker/README.md) says that it can work. Most of its ideas existed already. We
read these projects on 27 December 2026, without running them.

| | What it does | What is different here |
|---|---|---|
| [robotics-agent-skills](https://github.com/arpitg1304/robotics-agent-skills), at `d55c529` | The closest. Ten of its agent skills teach a coding agent to write a program from checked steps, repair it on some scenes, freeze it and test it on others that it never saw. It also has programs that run on two arms, one of them the SO-101 | It is made for people who program. Ours asks what someone wants in plain words, and they approve the plan, the scene and the check for success |
| [CaP-X](https://github.com/capgym/cap-x), at `0743b9c` | A benchmark with 39 tasks for coding agents that control arms, and a library of steps that it collects from good runs. It needs a CUDA graphics card | A tool instead of a benchmark, on an ordinary laptop. What comes out is a robot skill with a version, which other people can install and check against their arm |
| [AgenticROS](https://github.com/agenticros/agenticros), now called Corebrum Synapse, at `f80355f` | An agent moves a robot with ROS 2 while it runs, by naming one action after another | The agent is only there while the robot skill is written. Later runs don't need it, and do the same thing for the same scene |

What we reuse are ideas, and no code: checks inside the program after each step, one change at a time starting at
the first step that went wrong, and a last test on scenes that nobody has seen.

What we add is that ropaca itself enforces the rules, because an agent can forget instructions. It draws the
seeds of the last test, counts how many of them there were, shows all of their results, and notices if the
scene or the check was changed after the user approved it.

## ROS 2

[ROS 2](https://docs.ros.org) is the common language of research robots, and most arms in it are driven
through [ros2_control](https://control.ros.org). ropaca doesn't need ROS and won't. [A separate package](../ros/README.md)
connects the two in both directions. It is untested on hardware.

[lerobot-ros](https://github.com/ycheng517/lerobot-ros) already connects LeRobot to ROS arms, for Jazzy.
If you want to record data or run a LeRobot policy on such an arm, use it. We read its source on 27
December 2026, at commit `dabe6c6`, before planning our own bridge.

| | lerobot-ros | Ours |
|---|---|---|
| Reading the arm | `/joint_states`, matched by joint name | The same |
| Moving the arm | ros2_control's position or trajectory controller, or MoveIt Servo | Only the trajectory controller |
| Moving the gripper | A trajectory, or the `GripperCommand` action | A trajectory, or the newer parallel gripper controller. ROS 2 Lyrical no longer has the older one |
| Describing the arm | A Python class for each arm, with joint names and limits | A draft made from `/robot_description`, which you confirm |
| One command | A single point without a time or an end | A short trajectory that ends at rest, so the arm stops if ropaca dies |
| Where it runs | In LeRobot's own Python, which has to match ROS's | In ROS's Python, connected to ropaca by a local socket |
| Other programs that move the arm | Not looked for | A warning. ropaca can't block them |
| From ROS to the other side | Not covered | MoveIt drives a ropaca arm, and robot skills become a ROS action |

What we reuse are its ideas: how it finds joints by name, and that a gripper needs two ways to be driven.
We haven't copied its code.

## What we reuse

- [MuJoCo](https://github.com/google-deepmind/mujoco) simulates the arms, draws what their cameras see and
  shows them in the browser.
- [OpenCV](https://opencv.org) checks our own image processing in the tests.
- The [SO-101](https://github.com/TheRobotStudio/SO-ARM100) by TheRobotStudio is the first arm, with the
  model from [MuJoCo Menagerie](https://github.com/google-deepmind/mujoco_menagerie).
- LeRobot trains and runs learned robot skills, as described above.

[THIRD_PARTY.md](../THIRD_PARTY.md) lists every file in this repository that someone else made.

## Close relatives

| Project | What it is | Main difference |
|---|---|---|
| OpenRAL | YAML robots, versioned robot skills, a safety layer and simulation | Built for Ubuntu and ROS 2. New hardware needs a Python class. The result files in its repository come from simulators, and it also shows scored clips that it says are from real hardware |
| RoboSkillHub | A catalogue of 211 robot skills, mostly for YAM and Franka arms | It chooses robot skills for a coding agent. Its folder for verified results is still empty |
| skillpack | "Checks your robot's capabilities before it moves" | Compares numbers such as joint count, with no arm geometry. Quiet since July 2026 |
| Roboglot, formerly quackd | A language model picks each robot action | ropaca's robot skills are ordinary programs that do the same thing each time |
| Inspect Robots | Tests any policy on any robot or simulator | It evaluates. It doesn't package robot skills |
| [RoboSandbox](https://github.com/amarrmb/robosandbox) | Any arm from a model and a YAML file, with a reach check | Simulation only |

Robot Skill Hub, a catalogue for coding agents that has a name close to RoboSkillHub's, was offline
when we checked.

## What we learned from them

- Pin a robot skill to a commit and a SHA-256 hash, and keep a lock file (RoboSkillHub).
- Only ever add to the index, and let CI check each entry ([dora Hub](https://github.com/dora-rs/dora-hub)).
- Write `unknown` instead of guessing, and say who reported a result (Robot Skill Hub).
- Publish the failures too (RoboColosseum, OpenRAL).

SkillCrate also calls its file `skill.yaml`. The two formats are unrelated.
