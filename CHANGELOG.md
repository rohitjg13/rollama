# Changelog

What changed for people who use ropaca. Versions follow [semantic versioning](https://semver.org).

## 0.7.2, 1 January 2027

- **The two neural networks work more often, above all on the SO-101,** because of a mistake in ropaca and not in them. A finger that swings dips lower while it closes. If a network put the hand very close to the
  table, ropaca held the whole arm there until the time was up. Now a network's hand stays as high as that of every other robot skill. In the same 800 simulated scenes for each,
  `pick-red-cube` now works in 757 instead of 736, and `put-red-cube` in 737 instead of 702. On the SO-101 that is 89 instead of 73 of 100, and 93 instead of 62. Depending on the arm,
  `pick-red-cube` now works in 85 to 100 of 100 scenes, and `put-red-cube` in 65 to 100 of 100 scenes.

## 0.7.1, 31 December 2026

- **New: results with an arm that you have described yourself.** `ropaca submit` also sends the arm's profile and model, after showing them to you. The website shows such results apart from
  the arms that come with ropaca, with the name of whoever described the arm. They are community reported, and never make an arm Verified.
- Fixed: `ropaca submit` only compared the name of an arm, so a changed copy of the SO-101's profile could have passed for the SO-101. Every run now records a hash of the arm's profile and
  model, and only tests with exactly the arm that comes with ropaca are sent under its name. Tests from before this version don't have that hash, so they can't be sent. Nobody had sent any
  results yet.
- ropaca no longer shows Hugging Face's hint about a login while it downloads a neural network. Nobody needs one for that.

## 0.7.0, 31 December 2026

A better neural network, and a second one for another task. **Everything is still untested on hardware**, and all numbers are from simulations.

- **`pick-red-cube` works more often.** In simulation, it picked up the cube in 73 to 100 of 100 scenes, depending on the arm. In all, that is 736 of the same 800 scenes in which the last
  version managed 668. The new network has also learned from examples in which the hand was a little beside its way, and remembers what the arm hides from the camera.
- **New: `ropaca run put-red-cube`** picks up the red cube and puts it into an area on the left, with a neural network for any arm that fits. In simulation, it worked in 62 to 100 of 100 scenes, depending
  on the arm, and four of the eight arms were not in its training. [How both were made, and what failed](experiments/stack/README.md).
- Fixed: after a fast movement by a neural network, the hand of some arms stood up to 3 cm beside its place for a few seconds. ropaca had taken it for sagging that every motor is a little late while it moves.
- Arms with seven joints lean their hand less when a neural network works close to their base.
- `skill.yaml` has two new fields for neural networks that only know the hand: `trained_on.remembers` and `action.follows`. [All fields](docs/skill-yaml.md).
- The first time, ropaca downloads the new network (206 MB). The old one stays on the disk, in the folder `models` of ropaca's data.

## 0.6.1, 31 December 2026

- **Neural networks run with Python 3.14.** Before, LeRobot didn't start there, and `uv` takes that Python by itself. ropaca also repairs what an older version has installed.
- Recording and training work with Python 3.14 on a Mac. On Linux, a part of LeRobot isn't made for it yet. There, ropaca says so before it downloads anything, and names the command that helps:
  `uv tool install --python 3.13 ropaca`.

## 0.6.0, 30 December 2026

One neural network for any arm that fits, tested on eight so far. **Everything is still untested on hardware**, and all numbers are from simulations.

- **New: `ropaca run pick-red-cube`**, the first built-in robot skill with a neural network. In simulation, it picked up the cube in 56 to 98 of 100 new scenes, depending on the arm.
  The first time, ropaca asks before it downloads [the network](https://huggingface.co/rohitjg/ropaca-pick-red-cube) and what it needs. It doesn't run on Windows yet.
- A robot skill with a neural network can run on any kind of arm that fits, if its network only knows the hand and not the joints. ropaca hides the arm in the
  camera's picture, shows it as a camera in the usual place would see it, and turns what the network says into joint angles. In simulation, one network that learned with
  four arms picks up a cube with eight. `ropaca check` says on which arms such a network has learned, and on which it was only tested. See
  [the experiment](experiments/any-picture/README.md).
- Everybody can try such a network in simulation, also on an arm where nobody has tested it. It only moves a real arm if it learned on that kind of arm, or if it worked in at
  least half of 20 or more simulated trials there.
- `ropaca ros`: if ROS cancels a movement and asks for the next one at once, the arm brakes first and then moves. Before, it sometimes stopped again and
  said that it would have moved faster than it may.
- `ropaca skill new --from` says so if a robot skill is a neural network and has no code to start from.

## 0.5.1, 30 December 2026

Three more arms, a camera that may be moved, and fewer mistakes in a crowd. **Everything is still untested on hardware**, and all numbers are from simulations.

**If you use 0.5.0 on Windows, please update.** There, ropaca ended with an error as soon as the live view had closed.

- The camera may be moved after `ropaca calibrate`, if the printed sheet stays on the table. Before each run on a real arm that has to see, and in
  `ropaca doctor`, ropaca looks for the sheet. If the camera was moved, it says by how much, asks, and works out the new place without the arm. It
  can't tell a moved camera from a moved sheet, so you have to know which it was. This is **untested on hardware**.
- ropaca can simulate on Windows. After every change, an automatic test tries that on one of GitHub's computers. **No person has used it there
  yet**, so tell us what you see. Real arms and neural networks are refused on Windows, with the reason. See
  [what else is different](docs/troubleshooting.md#on-windows).
- What the motors are told now keeps all limits, also with the correction for an arm that hangs down under its own weight: the speeds, the space,
  the table and the arm itself. Before, only the range of each joint was checked. So a wrong reading could send the hand into the table, and after a
  stop the motors got a jump of some degrees. We found this in tests with fake arms. **Untested on hardware.**
- The other side of that: at the very edge of its space, an arm that hangs down may stay one or two degrees further from its place than before, because its
  motors may not be told to go further.
- Three more simulated arms: the UFACTORY xArm 7 (`xarm7`), the ViperX 300 S (`vx300s`) and the ARX L5 (`arx-l5`). All built-in robot skills
  suit them. In simulation, each picked up the red cube in 20 of 20 trials. The xArm 7 drew the star in 10 of 10, and
  the next point is about the two others. This is **untested on hardware**.
- With `ctx.arm.draw`, and so with `draw-shape`, an arm now slows down by itself where its pen would leave the line. The simulated WidowX and the L5 now draw the
  star and the circle in 10 of 10 trials each, and in 0 of 10 before. They take about one and a half times as long. The ViperX still fails at both. The
  SO-101 is as fast as before. An arm with hobby servos can't say where it is, so nothing changes there, and ropaca says so. **Untested on hardware.**
- ropaca tells two things of the same colour apart if one stands behind the other and they touch in the picture. Before, it found neither, and
  most lost games of `tic-tac-toe` were lost because of that. If too much of one is hidden, it still finds neither.
- Where other things stand close, the hand opens only a little to pick something up and to let go of it. Before, it always opened all the way, and
  its fingers pushed the neighbours out of their place. That helps every robot skill that looks for what stands around.
- An arm with seven joints no longer lets its hand come down on the way from one place to another, where it could hit what stands on the table.
- `tic-tac-toe` looks at the winner's row in the end, and straightens it if it is crooked. With these three changes, the player won
  119 of 120 simulated games on four arms, in scenes that nobody had seen before. Without them, it won 112 of the same games.
- In simulation, an arm whose model gives its parts a material can hold a pen. Before, `draw-shape` never started on such an arm.

## 0.5.0, 29 December 2026

Six more robot skills, sharing robot skills with others, and the way to neural networks. **Everything is still untested on hardware**, and all numbers are from
simulations.

**If you use 0.4.5, please update,** because of two security problems:

- With `ropaca ros --allow-moves`, any program in the ROS network could start any folder on
  this computer as a robot skill. Now it can only name an installed or built-in one. And `ropaca run` and `test` could run Python files that
  happened to be in the current folder, if they were called like one of ropaca's packages.

### More robot skills

- Six more robot skills are built in: `stack-cubes`, `sort-by-colour`, `press-button`, `draw-shape`, `dance` and `tic-tac-toe`. How often each worked in
  simulation is in its README. All of this is **untested on hardware**.
- `ropaca show` says what a robot skill does, what it needs and who made it, also before you install it.
- `ctx.time` tells a robot skill how many seconds it has been running. Without that, it couldn't keep to a beat. The SDK is version 0.1.2 now.
- With `within_mm`, the check `lines_drawn` allows less than 5 mm of error.
- With `some_may_be_missing: true`, the check `object_in_area` can judge a table on which some of the things aren't there from the start.

### Sharing

- `ropaca search`, `pull`, `update` and `rm` find, install and remove robot skills that others share. Before it installs one, ropaca shows who
  made it and where its code is, and asks. It refuses files that aren't exactly those in the list, and versions that were revoked, also when they
  are installed already. **The public list is still empty.**
- `ropaca search --arm so101` also says which robot skills suit an arm, before you install them. If one of them needs a newer ropaca, only that
  one can't be installed.
- `ropaca skill validate` checks whether others could use your robot skill, looks for passwords and paths with your name in them, and tries it in
  simulation.
- `ropaca publish` puts a robot skill in your own GitHub account and asks for a place in the public list, with a pull request. The model of a
  learned one goes to Hugging Face. It shows every file first and asks, and uses the login of `gh` and `hf`. `ropaca withdraw` takes a version back.
- `ropaca submit` sends all results that `ropaca test` recorded for a robot skill, as "community reported". The website shows them
  next to our own, and says that nobody has checked them. There are none yet.
- **Nobody has published or sent anything for real yet**, only to programs that play GitHub and Hugging Face. See
  [the guide](docs/share-a-skill.md).
- [SAFETY.md](SAFETY.md#report-a-harmful-robot-skill) says how to report a shared robot skill that does harm.
- A new robot skill from `ropaca skill new` has a `LICENSE` file.
- `ropaca run a/b` now means the robot skill `b` by the author `a`. For a folder that is here, write `./a/b`.

### Neural networks

- ropaca can run learned robot skills: neural networks of the kind ACT that were trained with LeRobot 0.7.1. **No trained one exists yet**, and all
  of this is **untested on hardware**. So far a model with random weights has moved a simulated SO-101, which shows that it runs and nothing more.
- LeRobot and PyTorch get an environment of their own, the first time that you run a learned robot skill. ropaca says how large the download is and
  asks first, or you agree with `--yes`. Everybody else still doesn't need PyTorch.
- A learned robot skill only runs on the kind of arm that it was trained on. `ropaca check` says why it is refused on others.
- If a model has only ever seen simulated pictures, ropaca says that you should expect it to fail on a real arm.
- Before a learned robot skill moves anything, ropaca measures how long the model thinks, because a real arm stands still meanwhile. It warns if
  that is more than a quarter of the time that the arm then moves, and refuses if it is longer than that time. Both limits are guesses. A
  simulation waits for the model, so ropaca says beside those results that they don't contain the delay.
- `--device` in `ropaca run` and `ropaca test` chooses what runs the model: `cuda`, `mps` or `cpu`.
- A learned robot skill can bring a picture from its training, as `trained_on.reference_images`. Before a real arm moves, the browser shows it
  over what your camera sees, so that you can put things where they were. This is **untested on hardware**.
- In `skill.yaml`, a learned robot skill needs two more fields: `action.seconds` and `trained_on.simulated`. Its weights can also be in its own
  folder, as `./weights`.
- [A plugin](lerobot_robot_ropaca/README.md) lets LeRobot's own programs record with a ropaca arm and move it, through ropaca's safety layer. On a
  real arm, you have to agree in the terminal first. It is **untested on hardware**, and isn't on PyPI. Policies and datasets that were made with
  LeRobot's own SO-101 driver don't fit, because its zero points are others.
- `ropaca record` records examples for a neural network with your arm, through LeRobot. You move the arm with an SO-101 leader arm or
  with the keyboard. A real arm asks first. It refuses a camera picture that is too dark. The examples stay on your computer. This is
  **untested on hardware**.
- `ropaca finetune` trains a learned robot skill on your examples and makes a new one from it. It shows LeRobot's command first, and only
  runs it after a yes. `--cloud` explains how to do it on a rented computer, and starts nothing. So far we have only trained for a few
  steps with it, to see that it works, so **nothing useful has come out of it yet**.
- Datasets that the plugin records with a simulated arm now have a robot type that ends with `_simulated`.

### And

- Results on a real arm only count for exactly the files that were tested. If you change your robot skill, the count starts anew.
- The guides are also on the website, at <https://ropaca.rohitjg.com/docs/>.
- The website has a page for each robot skill and each built-in arm. It says what fits and why not, how often it worked in simulation, and
  that all of it is **untested on hardware**. If you choose your arm there, your browser remembers it and nobody else gets to know.
- `ropaca report` writes a file about a run that went wrong, for a bug report. It leaves out your name, your folders and serial numbers, shows
  you all of it, and sends nothing.
- Three new pages: [what helps if something doesn't work](docs/troubleshooting.md), and all fields of [skill.yaml](docs/skill-yaml.md) and
  [profile.yaml](docs/profile-yaml.md).
- On a Linux computer without OpenGL, such as a server, ropaca says what to install. Before, a robot skill that has to see ended with many lines
  of an error in Python. `ropaca doctor` looks for that too.
- `ropaca setup` also works if the old settings can't be read any more. It keeps them as `config.old` and `calibration.old`. Before, nothing
  worked until you deleted the file.
- ropaca names both extras when it tells you to install one, because `uv` takes away the one that it isn't told again.
- `-h` is short for `--help` everywhere, and a forgotten quote, as in `--object red cube`, is explained.
- `ropaca replay` says which files it wrote, `ropaca list` shows each line as soon as it is known, and more errors say what to do next.
- `ropaca profile export` needs `--arm` if no arm is set up. Before, it copied our SO-101, with your name as its author.

## 0.4.5, 28 December 2026

Programs in ROS 2 can use your ropaca arm, and arms in ROS can use a webcam.

- `ropaca ros` shows your arm to programs in ROS 2. With `--allow-moves`, they can also move it, through the same action that MoveIt uses. ropaca
  checks each movement before it begins, and says why it refuses one.
- They can start robot skills too, with the same checks as in `ropaca run`. A real arm has to have done it once with you beside it.
- `ropaca calibrate` works with an arm that runs in ROS, so that such an arm can run robot skills that have to see. In 0.4.1, ropaca would have
  refused every picture there, because the arm and the camera had different clocks.
- `ropaca setup --arm ros2` tells you if the arm stands right at the end of a joint. Before, it couldn't begin from there later.
- All of this is tested with ROS programs in Jazzy and Lyrical, and with MoveIt moving a homemade arm, but only in simulation. It is
  **untested on hardware**. See [the guide](ros/README.md).
- Holding Ctrl+C down no longer ends in a long error message now and then.

## 0.4.1, 27 December 2026

The first version on [PyPI](https://pypi.org/project/ropaca/), so installing it has become shorter: `uv tool install ropaca`.

- Arms that run in ROS 2, with a [bridge](ros/README.md) that you start next to them. ropaca itself still doesn't need ROS. `ropaca setup
  --arm ros2` reads the arm's description, and asks for what ROS doesn't know. Tested with ROS's own controllers in Jazzy and Lyrical,
  but **untested on hardware**. Robot skills that have to see don't work with such an arm yet. ropaca warns you about other programs in
  ROS that can move the arm too.
- While you set up a homemade arm, the number of a joint appears as soon as the keys work.

## 0.4.0, 27 December 2026

Homemade arms, and an easier way to write robot skills. Real arms of every kind are still **untested on hardware**. All results so
far are simulated.

- `ropaca skill new my-skill` makes a folder with a robot skill that already runs, for you to change. With `--from
  pick-cube` it begins as a copy of that one.
- [Your first robot skill in 10 minutes](docs/first-skill.md), a guide in which an arm draws a house.
- Four new steps for robot skills: `ctx.arm.put_down`, `push`, `press` and `draw`. ropaca plans them for each arm.
- Buttons to press and a pen to draw with, in simulation. Two more ways to tell whether a robot skill worked go with
  them: `buttons_pressed` and `lines_drawn`.
- In a scene, `world.place` can put something at an exact place, `world.keep_free` keeps a place empty, and
  `world.give_pen` gives the hand a pen.
- `ropaca logs` says where everything ended up in a simulated run, and `ropaca replay --picture` makes a picture of it.
- `ropaca replay --clip` makes a clip of a run, as a PNG that moves in browsers and on GitHub.
- If a robot skill has options, you can now agree to several choices with `ropaca skill scene --approve`, and each of
  them gets final tests of its own. Adding results to the README no longer counts as a change to the robot skill.
- Homemade arms with hobby servos and an ESP32 board. All of it is **untested on hardware**, so begin with
  [how to add your arm](docs/add-your-arm.md), the [wiring guide](docs/wiring.md) and the
  [checklist](docs/hardware-checklist-homemade.md).
- `ropaca setup --arm homemade` sets one up without a model and without programming. You measure a few lengths with a ruler and turn
  each joint with the arrow keys. ropaca draws the arm from that, and checks it with a sheet of paper. What you have measured is kept
  if you have to stop in the middle.
- `ropaca flash` puts our program on the board. It stops the arm by itself if the computer goes silent.
- `ropaca calibrate` works with such an arm too. It only has power while it touches the sheet.
- `ropaca profile export` copies the description of your arm to a folder, for others who have built the same one. `ropaca profile
  import` adds theirs, and `ropaca profile validate` finds mistakes in one.
- In `ropaca control`, a single tap on a key now turns a joint by less than a degree, for places that have to be exact.
- An arm with hobby servos is switched on one servo at a time, with a warning before each of them, because each can jump.
  Before each start, ropaca asks whether the arm still holds itself, because its board can't notice that the servos had no
  power for a while. `ropaca logs` and `ropaca control` say that its positions are estimated.
- `ropaca stop` now also works in the very first instant of a run. Before, it could say that nothing reacted, and the arm
  moved all the same.
- If the computer was busy for a moment, ropaca could say that the arm's cable was loose, and stop. It waits a little
  longer now.
- `object_lifted` now needs `object:`, so that it is clear what has to be in the hand. **If your robot skill uses this
  check, add that line to its `skill.yaml`.**
- What a simulated hand holds no longer slides through its fingers. All success rates were measured again.
- The arm picks a posture that it can get to, and home from, without hitting anything. If something is in the way, it
  tries detours. Before, it sometimes gave up.
- The [guide](docs/write-a-skill.md) says what a robot skill can ask of an arm and where all arms can reach, and has a
  longer example.

## 0.3.0, 27 December 2026

Real arms, and everything about them is **untested on hardware**. All results so far are simulated.

- An arm can turn in simulation even if its model lets the base overlap with the part above it. Models of
  homemade arms often do.
- A fifth arm for `pick-cube` in simulation: the ReactorX-200.
- `ropaca doctor` checks your computer, and once an arm is set up also its cable, servos, voltage and
  calibration. Nothing moves. With `--config` it shows each setting and where it comes from.
- Real arms with smart servos, such as the SO-101. All of it is **untested on hardware**, so begin with the
  [checklist](docs/hardware-checklist-so101.md). Someone at the terminal has to agree before the arm moves, and
  until a robot skill has worked once on this arm it gets at most a quarter of the arm's speed. The space bar, Ctrl+C, Ctrl+Z, closing the terminal and
  `ropaca stop` in another one all stop it. `ropaca stop --release` lets go of the arm.
- `ropaca setup` learns an arm while you move it by hand: which servo is which, how far each joint turns and
  where it is at zero. The motors stay off.
- `ropaca calibrate` finds out how a camera sees and where it stands, with a printed sheet that the arm
  touches. Real cameras need `ropaca[camera]`.
- `ropaca test` works on a real arm too. The computer chooses where each thing goes and shows the outlines
  in the camera's picture.
- `ropaca control` moves an arm with the keyboard. A joint only turns while its key is held. It works with
  simulated arms, and is untested on hardware.
- More ways to tell whether a robot skill worked: things that lie in an area, are stacked, stand in a row or were
  touched in the right order. A robot skill names one of them in its `skill.yaml`. ropaca's first answer to
  `ctx.check_success()` now counts, and asking again doesn't change it.
- `ropaca skill scene` shows a picture of the scenes that a robot skill is tested in and says when a run counts as a
  success. Once you agree to that with `--approve`, `ropaca test --final` does 100 trials in new scenes and lists
  every final test so far.
- A trial doesn't count if everything already is as it should be before the arm has moved.
- 199 of 200 is no longer called 100%.
- Closing the terminal while a robot skill runs counts as stopping it, and no longer as a mistake.

## 0.2.0, 27 December 2026

Everything still runs in simulation. Untested on hardware.

- Four more simulated arms: the WidowX 250 S, the Franka Panda with seven joints, the Kinova Gen3 lite and the
  small Koch arm. `pick-cube` runs on the first three without a change. The Koch arm can't reach far enough,
  and ropaca refuses it with that reason.
- Known problem: an arm can't turn in simulation if its model lets the base overlap with the part above it.
- An arm that hangs down under its own weight now still gets where it should be. Before, a soft arm could
  lean on the table with its hand.
- `ropaca test` no longer hangs if Ctrl+C is pressed a second time while it is stopping.
- A mistake in an arm's profile that only shows once the arm is built gets an explanation, not a traceback.
- The parts of an arm may come closer than 5 mm to each other right beside a joint, where many arms are built
  that way. Parts that the model's own file lists under `<exclude>` aren't checked against each other.
- How low a hand can go is no longer decided by the nearest place that the arm can reach, where its own base
  may be in the way. The ViperX 300 S held cubes by their upper edge because of that, and lost most of them.
- The check gives the right distance for arms that can only point straight down close to the table, such as
  the Hiwonder NexArm. It said 20 cm where 25 cm is possible.
- A thing that is too low for a hand is refused with the reason. Before, the fingers closed above it.
- A simulated hand moves with the motor from its own model, also if that motor pulls on both fingers at once.
  Before, ropaca replaced such a motor with a weaker one, and the hand of the xArm7 never opened.
- A model whose default style names a material no longer crashes ropaca.
- An arm is no longer refused because its open hand would hit its own base, if the hand fits when it is
  turned.
- Arms with six or more joints are no longer refused for places that they can only reach in another posture
  than the first one tried, and they avoid long swings.

## 0.1.0, 27 December 2026

Everything runs in simulation. Untested on hardware.

- The project begins. The design is written down.
- The project is now called ropaca. It was rollama before, which is too close to Ollama.
- `ropaca run`, `check`, `list`, `test`, `logs` and `replay` work in simulation. There are two skills, `wave`
  and `pick-cube`, and one arm, the SO-101. `ropaca demo` shows both skills.
- `pick-cube` finds a cube in a camera image and picks it up in 100 of 100 simulated scenes. The numbers are
  published, and measured again every night.
- There is a page at <https://ropaca.rohitjg.com>, which updates itself from this repository.
