# If something doesn't work

`ropaca doctor` looks at your computer and at your arm, and says what to do about what it finds. Nothing moves. If your problem
isn't on this page, [tell us](https://github.com/rohitjg13/ropaca/issues/new?template=bug.yml), with the command and all that it said.
If a run went wrong, `ropaca report 7` writes a file about run 7, and leaves out your name, your folders and serial numbers. Nothing is sent.

**Nobody has used ropaca with a real arm yet.** What this page says about cameras, cables and motors was only tried with fake ones, so it
is untested on hardware.

## Installing it

| What you see | What helps |
|---|---|
| `command not found: uv`, or `uvx` | [Install uv](https://docs.astral.sh/uv/getting-started/installation/), and open a new terminal |
| `command not found: ropaca` | Run `uv tool update-shell`, and open a new terminal |
| `No matching distribution found for ropaca`, from `pip` | Your Python is older than 3.12. Use uv, which gets a newer one by itself |
| `Failed to fetch: https://pypi.org/simple/ropaca/` | uv can't get to the internet. If you need a proxy, uv and ropaca take it from the variable `HTTPS_PROXY` |
| `No such command`, or that a command isn't available yet | Yours is older than this page: `uv tool upgrade ropaca`. With `uvx`, write `uvx ropaca@latest demo`. [The changelog](../CHANGELOG.md) says which version has what |
| `esptool` or OpenCV `isn't installed`, although it was | uv only keeps what you name the last time, so name both: `uv tool install "ropaca[camera,flash]"` |

`uv tool uninstall ropaca` removes it. Your runs, your settings and what LeRobot needs are in a folder of their own. `ropaca doctor --config`
says where, and you can delete it too.

## Typing a command

- Words that belong together need quotes: `--object "red cube"`.
- `ropaca run pick-cube --help` shows the options of one robot skill, and `ropaca --help` all commands.
- A robot skill of your own is a folder, so its name begins with `./`, as in `ropaca run ./my-skill`. You have to be in the folder that contains it.
- "I can't look for ..." means that ropaca doesn't know this thing. It knows a red, orange, yellow, green, blue or purple `cube`, `block`, `ball` or
  `button`.
- A long message with "Problem" and "Fix" is about a line in one of your files. [This page](skill-yaml.md) has all fields of `skill.yaml`, and
  [this one](profile-yaml.md) those of `profile.yaml`.

## No picture in the browser

- Open the address after `Watch it at` yourself, in a browser on the same computer. No other computer can open it.
- ropaca waits for the browser for 8 seconds, and then begins without it. `ropaca replay` with the number of the run shows it again.
- The page only works until the run has ended.
- If there is no such line, the output goes to a file or to another program, or you wrote `--headless`.
- On a computer without a screen, `ropaca replay 7 --headless --clip run.png` makes a moving picture of run 7, which you can copy to another one.
- "OpenGL doesn't work on this computer": then a simulated camera sees nothing, and robot skills that have to see fail. That happens on
  servers and in containers. On Ubuntu and Debian, `sudo apt-get install libegl1 libgl1-mesa-dri` helps. A graphics card isn't needed.

## On Windows

ropaca only simulates there, and it takes version 0.5.1 or newer. An automatic test tries that on GitHub's computers, but no person has used it on Windows
yet. So please [tell us](https://github.com/rohitjg13/ropaca/issues/new?template=bug.yml) what you see, also if it works.

- "Real arms need Linux or a Mac": that is on purpose. [Why](decisions.md).
- "can't run or train neural networks on Windows yet": they need Linux or a Mac too.
- "OpenGL doesn't work on this computer": a newer driver for the graphics card may help. A computer without such a card, for example a virtual
  machine, can draw with [Mesa](https://github.com/pal1000/mesa-dist-win), as our test does.
- If your own robot skill starts another program, that one goes on when the robot skill has ended.

## The robot skill doesn't suit the arm

`NOT COMPATIBLE` means that nothing has moved. An `x` marks what is missing:

| | What helps |
|---|---|
| `reach` | The hand can't work everywhere it would have to. `ropaca list --arm wx250s` shows what suits another arm |
| `gripper` | It doesn't open far enough |
| `payload` | The thing may be too heavy. For a homemade arm, this number is a guess. If you know better, change `payload_g` in its `profile.yaml`. That is in `arms`, where `ropaca doctor --config` says that your files are |
| `joints` | To pick something up from above, an arm needs 5 joints |
| `model` | A neural network only runs on the kind of arm that it learned on. A few know only the hand, and they also run where someone has tested them |

You can make a copy that asks for less. `ropaca skill new my-pick --from pick-cube` does that, and in its `skill.yaml`, `radius_mm` says how near
and how far away the arm has to work. A smaller region suits smaller arms, and then things have to lie there.

## The results are worse than ours

- **Twenty tries say little.** "19 of 20" can come from a robot skill that works 76 or 99 times out of 100, so it doesn't contradict our 100 of 100.
  Try it with `--trials 100`.
- Compare the same arm and the same options. [Our numbers](../README.md#does-it-work) are mostly from a simulated SO-101, and some robot skills are worse on others. Balls, for
  example, roll away from `pick-cube`.
- `ropaca logs 7` says what happened in run 7, and `ropaca replay 7` shows it. `--seed` with the number from the log sets the same table again.
- If your own robot skill fails now and then, leave more room between things. ropaca often sees them 3 to 6 mm beside where they are.
- "The skill's scene wasn't ready after ... seconds": your computer is busy with something else. Such a try isn't counted.
- **Simulated results say little about a real arm.** For that, we have no numbers yet.

If yours are clearly worse in 100 tries, please tell us.

## The settings can't be read

| What you see | What helps |
|---|---|
| "Problem" and "Fix" for `config.yaml` or `calibration.yaml` | `ropaca setup` makes new ones, and keeps the old as `config.old` and `calibration.old`. If you have no real arm, delete the file |
| "It is the one that is set up here" | The profile of your arm is gone. Run `ropaca setup`, or add `--arm so101` for a simulated one |

## The arm isn't found

Untested on hardware.

| What you see | What helps |
|---|---|
| "No ... is plugged in", or "There is no arm on ..." | Plug its USB cable in. Some cables only charge, so try another one |
| "Another program is using the arm" | Close that one. It may be a second ropaca, or LeRobot |
| "You aren't allowed to use ..." | On Linux: `sudo usermod -aG dialout $USER`. Then log out and in again |
| "None of the servos answers" | Switch on the power supply of the arm. USB alone isn't enough |
| "... doesn't answer. Is the cable to it loose?" | The cable to it is loose, or the one to the servo before it |
| "The arm's board doesn't answer" | The ESP32 needs our program: `ropaca flash`. If that can't connect, hold down the button BOOT on the board |

## The arm doesn't move

Untested on hardware.

| What you see | What helps |
|---|---|
| "... because no real ... is set up" | Run `ropaca setup`. If you have done that, `ropaca doctor --config` shows which arm ropaca uses. `--arm` and the variable `ROPACA_ARM` choose another one |
| "This arm isn't calibrated yet" | Run `ropaca setup` to its end |
| It asks for `go` | Only that word starts it, so that nothing moves by accident |
| "The arm can't start here" | Bring it close to its home pose by hand. `ropaca control --sim` shows that pose |
| "Something may be in its way, or its motor is too weak" | Look for what blocks the joint, and at the power supply |
| It is very slow | It only gets a quarter of its speed until the robot skill has worked once |

If the arm does something that it shouldn't, switch its power off. The space bar stops it too. [SAFETY.md](../SAFETY.md) says more.

## The camera isn't found

Untested on hardware.

| What you see | What helps |
|---|---|
| "Cameras need OpenCV" | The message has the command that installs it |
| "Camera ... can't be opened" | Close other programs that use it, such as a video call. On a Mac, allow the terminal to use it: System Settings, Privacy & Security, Camera |
| "This computer has ... cameras called ..." | Plug in the camera that you calibrated, or run `ropaca calibrate` with another one |
| "it isn't calibrated yet" | Run `ropaca calibrate`. Do that again whenever the arm has been moved, because ropaca can't notice that |
| "... doesn't see the printed sheet where it was" | The camera or the sheet was moved. If you know which, say so, and ropaca works out the new place. If you don't, say `unsure`, and run `ropaca calibrate` again |
| "... so nobody notices if the ... camera was moved" | The printed sheet isn't on the table, something covers it, or there are two. If you have moved the camera, run `ropaca calibrate`. At its end, you can leave the sheet on the table |
| "... and this picture doesn't show how far" | Take away what covers the printed sheet, or put the camera closer to it. Leave the sheet where it is |

## LeRobot and neural networks

| What you see | What helps |
|---|---|
| "LeRobot couldn't be installed" | The lines above it say why. Without a connection, run the same command again later |
| It downloads a lot | That happens once. ropaca says how much before, and asks |
| "The model can't be loaded", because something is not callable | ropaca 0.6.0 and older can't run networks with Python 3.14. A newer ropaca can |
| "LeRobot can't record or train with Python 3.14 yet" | Only on Linux. Install ropaca with an older one: `uv tool install --python 3.13 ropaca` |
| "There are no examples in ..." | `--data` wants the folder that `ropaca record` got as `--out` |
| "The examples ... weren't recorded with ropaca or its plugin" | Record new ones. Other programs count the angles of the joints from another zero point |
| "learned on ... only" | It can't run on this arm. [Record examples](learned-skills.md) with yours |
| It learned from a real camera and fails in simulation, or the other way round | Expect that. It has never seen such pictures |

## ROS

With real arms, this is untested on hardware.

| What you see | What helps |
|---|---|
| "ropaca's bridge to ROS isn't running" | Start it in a terminal where ROS works: `ros2 run ropaca_ros bridge`. [How to build it](../ros/README.md) |
| "The bridge to ROS belongs to another version of ropaca" | Update both, and build the bridge again |
| "Something else in ROS can move this arm too" | End it if you don't need it. ropaca can't stop it |
| The arm is in ROS, but nothing can move it | Start `ropaca ros` with `--allow-moves`. Without that, ROS only sees the arm |

## Getting robot skills, and sharing yours

| What you see | What helps |
|---|---|
| "The list of skills can't be downloaded" | It needs the internet. What is installed already works without |
| "There is no shared skill called ..." | `ropaca search` shows all. **So far nobody shares one**, so it only shows those that come with ropaca |
| "This needs the program ..." | Install it. `gh` is [here](https://cli.github.com). Then sign in, with `gh auth login` |
| "is in the list already, with other files" | Write a higher `version` in `skill.yaml`. A published one never changes |
| `ropaca skill validate` finds something | It says how to correct it. [Share a robot skill](share-a-skill.md) says why |
