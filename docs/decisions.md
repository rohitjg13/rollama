# Decisions

Choices that someone might reasonably question later, newest last.

**The server pulls the website.** GitHub holds no key to the server, so a leaked repository secret
can't reach it. The cost is a delay of up to five minutes.

**The website's nginx file doesn't turn on HTTP/2.** Before nginx 1.25 that option applies to every
site sharing the port, and the server has others.

**JSON between the runtime and the worker.** Messages are small and few, about ten a second, so a
faster format would buy nothing. JSON is easy to read in a log and can't run code when it is loaded.

**The worker's own pipes, not a socket.** There is no address for another program to connect to, no
socket file to leave behind, and both sides notice at once when the other one dies.

**ROS 2 will stay outside.** The planned bridge is a program of its own, in ROS's Python, and talks to
ropaca through a local socket. For that, our messages have to stay plain JSON with a version number, so that
a program without any of ropaca's code can speak them. Joint names and angles will get messages of their own
and never enter the ones that a coded robot skill can send.

**Learned robot skills may see joint angles, as plain numbers.** A policy that was trained on joint angles needs
them, so for learned robot skills, and only for those, two messages carry numbers without names or units. The SDK
doesn't have them, and the runtime refuses them from a coded robot skill. The core rule still holds: pins,
motors, boards, limits and the arm's name never reach the policy.

**LeRobot gets an environment of its own.** It can't be an extra such as `ropaca[camera]`, because it needs OpenCV
4 and our cameras need OpenCV 5. All its packages are pinned with their hashes, in `src/ropaca/learned.txt`.

**The plugin for LeRobot comes along in ropaca's package.** `ropaca record` needs it, and on PyPI it would be a second
package to keep in step. It is 20 KB that only LeRobot imports, so nobody else needs PyTorch because of it.

**Trackio isn't installed.** LeRobot's extra for training brings it, and by default it sends the log of a training to
Hugging Face if you are logged in there. `ropaca finetune` also switches it off, in case someone has it.

**Examples say themselves whether they are simulated.** The robot type in a dataset ends with `_simulated` then. It is
the only field for that in LeRobot's format, and LeRobot refuses to mix datasets in which it differs.

**A policy's jumps are slowed down before the safety layer sees them.** The safety layer takes a far jump for a
mistake in ropaca and ends the run. A policy can predict one at any time. So the adapter makes a movement at the
arm's full speed of it, and ropaca says in the end how often that happened, because otherwise a bad policy would
look better than it is.

**A model that thinks for longer than the arm then moves is refused.** ropaca warns from a quarter of that time on.
Both limits are our guesses, `SLOW` and `TOO_SLOW` in `runtime/run.py`, because no real arm has run a learned robot
skill yet. A lower speed stretches the movements but not the thinking, so a slow first run can be fine and a faster
one later be refused.

**A robot skill asks for a `two_finger` gripper.** Some arms slide both fingers together. Others, such as
the SO-101, swing one towards the other. Most robot skills work with either, so that is the default, and
`parallel` or `pivot` is for the few that depend on the movement.

**A profile corrects the model file with two offsets.** Model files put their origin and tool point
wherever their author liked. `base_offset` and `tool_offset` move them to ropaca's frames, so the file
itself stays untouched and can be updated.

**Only learned robot skills state an `action`.** A coded robot skill's commands, such as `move_to`, already
say what they mean. A policy's numbers don't, so its manifest also states its joints, in order, and their
units. The policy file holds neither, and without them a policy for one arm would run on another.

**Scenes are data.** A robot skill's `scene.py` runs in the worker and returns a list of objects. Building
the simulation directly would put a stranger's code inside the trusted process.

**A run is judged by ropaca, not by its robot skill.** In simulation it looks where the object really is. On
a real arm it asks whether the gripper still holds something, and if the arm can't feel that, it asks you. A
robot skill that calls itself a success when it isn't would make every published number worthless.

**The table has to stand still before a robot skill begins.** A cube that starts inside the table is pushed
out of it, and to the judge that looked like a cube that was lifted. So ropaca first waits a third of a
second, and doesn't run a scene in which something moves by itself.

**A second Ctrl+C counts only after two seconds.** Ending the program at once sounds safer, but a key that
is held down repeats itself, and in 16 of 30 tries that interrupted the stopping, so that the simulated
arm was never told to stop. Now it was told in all 30.

**A simulated hand uses its own motor.** Many models close both fingers with one motor that pulls on a
tendon and is told a number from 0 to 255. ropaca measures what such a motor reads when the hand is open
and when it is closed, and works out the number from that. Only if a model has no motor that holds a
position does ropaca add one, with 10 N at the fingertips.

**The planner checks the whole swing of a finger.** A finger that pivots is lowest halfway. At a
height where both an open and a closed hand are clear of the table, it can still hit it in between.
So ropaca looks for the lowest height at which the hand can close completely, and works a little
above it.

**An arm that hangs down is told to go a little further.** Small motors give way under the arm's own
weight. With the published model of the WidowX 250 S, whose motors are soft, the hand ended up to 10 mm
too low and leaned on the table while it gripped. It still picked up 100 of 100 cubes, because the table
guided it. The checks had passed, but for a posture that the arm wasn't in. Now the safety layer adds
what is missing while the arm stands still, slowly and at most 9 degrees. In 100 new runs the hand was
at most 1 mm off when it stood still, and never closer to the table than 5 mm.

**Beside a joint, the parts of an arm may come closer to each other.** No joint is exact, so ropaca kept
5 mm between any two parts. In published models that forbade ordinary postures. The base of the I2RT YAM
and what turns above it are always 2 mm apart, and the ARX L5 leaves 3.6 mm there, so ropaca said that
the L5 can't work further out than 18 cm. But one degree of error moves the hand by millimetres, and a
part right beside the joint by a tenth of that. Now two parts may be closer than 5 mm if one degree of
error in every joint still can't make them touch.

**A model can say that two of its parts never touch.** Shapes for collisions are often rounder than the
real parts, and in the model of the Trossen WXAI two of them overlap in ordinary postures. Its author
listed them under `<exclude>`, and ropaca now believes that. A wrong `<exclude>` takes away protection, so
a profile's author has to look at that list.

**One robot skill on arms it wasn't written for, and what that took.** `pick-cube` was written on the
SO-101. The first other arms showed what ropaca still took for granted: how soft their motors are, how close
their parts sit, how low their hands go, and what drives their fingers. The paragraphs above and the
[changelog](../CHANGELOG.md) list those changes. After the last one, in commit `d5f5a3b`, we changed neither
ropaca nor the robot skill, and prepared two more arms without trying them. We chose beforehand which one
would decide, and that its first 100 runs would count:

- The **Kinova Gen3 lite** decided. It has six joints with sideways offsets, and fingers with two joints each. It
  picked up 100 of 100 cubes at the first attempt.
- The **ReactorX-200** passed the check, but picked up only 15 of 100. Its base and the part above it
  overlap by 2 mm in its model. Our simulation took that for a collision, and the friction kept the arm from
  turning. That was a fault of ours, and not of the arm or the robot skill, and models of homemade arms can
  have the same overlap. We fixed it after version 0.2.0. Since then, the arm picks up 100 of 100.

So the idea holds in simulation, but a new arm can still show something we got wrong. All of this is
untested on hardware.

**Whose arms are built in.** The files of a built-in arm are part of ropaca, so its licence has to name whoever made the arm.
Of six well-known arms in MuJoCo Menagerie we took three: the UFACTORY xArm 7, the ViperX 300 S and the ARX L5. The others wait:

- **AgileX Piper:** its licence names a person, and we haven't confirmed that this person speaks for AgileX. If so, it would be
  the next one.
- **Universal Robots UR5e with a Robotiq gripper:** neither licence names the maker, the two models would have to be joined, and
  we don't plan factory arms.
- **Unitree Z1:** its licence is clear. But its one moving finger turns in the middle of the hand, so the tip comes down as it closes.
  It pressed cubes onto the table instead of gripping them, and lifted 4 of 8 in simulation. With the finger that can't
  move 4 mm beside the cube instead of 12, it lifted 7 of 8. That distance is the same for all arms with such a hand, so changing it
  means testing the SO-101 again.

**The control loop asks for real-time treatment.** macOS wakes ordinary threads up to 10 ms late,
which is half a tick, and more than half of all ticks came late when we measured it. With the
system's real-time policy every tick was on time, even while Python was busy. If the system refuses,
the loop runs without it.

**Finding objects doesn't use OpenCV.** It was planned, and it worked. But it took 174 MB of 324 on
Linux, more than our limit of 300 leaves room for, and its packages for Macs need macOS 15. We used
eight small functions of it, which are now 150 lines of NumPy. In 80 rendered scenes both find the
same share of objects within one in 200, with the same accuracy, in 10 ms instead of 4. The tests
still compare the two. Real cameras may bring OpenCV back, as an extra.

**Two cubes that look like one patch are cut apart at the waist, and only if everything fits.** The camera looks down at
an angle. So a cube behind another one of the same colour often touches it in the picture, although there are two centimetres
of table between them. In the first pictures of 180 games of tic-tac-toe, such a patch was 2.6 to 3.4 times as large as the square of a
cube's side, and a single cube 1.1 to 1.8 times. The size alone would say that there are two, but not where they are. So ropaca takes the rim off a patch, pixel by pixel, until
more than one core is left. Without a dent, that never happens. Each part then has to be clearly a cube, block, ball or button, by the
piece of its outline that has table beside it. Together they have to be the whole patch, and there has to be table between them.
Otherwise ropaca finds none of them, as before, because a cube that isn't there is worse than one that is missing. Each of these
conditions is there because of wrong finds without it: parts of an arm in the same colour looked like blocks, half of a block
behind a cable looked like a cube, and a long bar with a notch looked like two blocks. Light and dark sides would show more, but
depend on the lamp.

**Our own messages for smart servos.** The SO-101's servos have a simple protocol, and LeRobot already
speaks it. But LeRobot 0.7.1 can't be installed without PyTorch, which is many times larger than ropaca.
What it uses underneath, the package `feetech-servo-sdk` 1.0.0, takes any answer that has the right servo's
number. One that comes late could pass for the answer to the next question, and so confirm a stop that never
got through. Our part for the messages has 160 lines. No question waits longer than 30 ms for its answer,
every stop is read back, and two questions in a row never ask for the same number of bytes, so that a late
answer fits none of them. Before a motor is
switched on, its servo has to confirm that its target is where it stands, because after power-on the target
is 0. The fake arm that tests this is written from the maker's documents and not from our driver, and
answers the examples in them byte for byte. It is untested on hardware.

**The zero points of an arm belong to its encoders.** Other programs store an offset in each servo, and
each has its own idea of it. ropaca adds that offset back before it calculates, so it still knows where the
arm is after another program changed it. If an offset puts the end of the servo's count inside a joint's
range, the servo would turn the long way round, and ropaca refuses to connect.

**Setup writes into the servos.** Each servo gets an offset, so that the end of its count lies outside the
joint's range, and limits that it keeps by itself, even if ropaca crashes. LeRobot does the same with its
own values. After ropaca's setup it will notice that they differ, and offer to restore its own. A servo that is
switched on outside its limits jumps back inside, and no stop can prevent that. So ropaca only connects if the
limits still have room for what it knows about the arm, and are narrower than those of a new servo. Whoever uses
both programs with one arm has to run `ropaca setup` again after LeRobot has calibrated it.

**The board of a homemade arm has its own rules, and they are tested on a computer.** A hobby servo does whatever the last pulse
says. So the board has to stop by itself when the computer crashes or the cable breaks. All of that is in one C++ class without
any of the chip's functions. The tests load it into Python and do things to it that nobody should try with a real arm.
In the first version, a pause on the board would have made a servo jump, and these tests found it. The finished program also
runs in CI in an emulated ESP32. It is untested on hardware.

**With hobby servos, every position is an estimate.** They never say where they are, so ropaca only knows what it last asked
for. That is why it says "estimated" wherever it shows such a position, and why it switches these servos on one at a time. The
calibration of such an arm has pulses in microseconds where others have an encoder's steps, in the same fields, and one number
more for each joint: how much longer the pulse gets for each degree.

**A homemade arm is drawn from five lengths.** Most people who build an arm have no model of it, and a guide that begins with
"first write a URDF" ends there. So the arm has to have its joints in one of three usual orders, and to stand straight up with
its servos in the middle. Then a ruler is enough. Each joint is measured at two places that anyone can see, straight and at a
right angle, because hobby servos of the same type differ in how far they turn for the same pulse. In simulation, arms that were
drawn this way pick up a cube with the same robot skill as all others.

**An unmeasured arm still moves through the safety layer.** While it is being measured, ropaca knows neither its lengths nor its
zero points. Instead of a way around the checks, setup uses a stand-in: an arm whose joints are the servos themselves, with slow
limits. What this can't do is notice that the arm is about to hit something, and setup says so.

**An arm with hobby servos is limp whenever someone has to reach under it.** It needs power to say where it is, but nobody should
lay a sheet of paper under an arm that can jump. So setup and calibration switch it off for that, and on again for the touching.
`ropaca test` is the exception: it leaves the arm on while someone lays things out between two trials, because every start is one more
jump. It says so, and asks to reach in from the side.

**ropaca asks a person whether such an arm still holds itself.** The board knows which pulses it sends, but not whether the servos have
power. If they had none for a while, all of them would jump back at once. So before each start, ropaca asks whoever sees
the arm. Unless the arm holds itself, its board first lets go of all servos, and then they are switched on one after another.

**A shared arm is a folder with only what it needs.** `ropaca profile export` copies the profile, its model and their licences, and
leaves everything else that lies there. It refuses models that use files from elsewhere on the computer.

**ropaca comes with the finished firmware.** Building it needs 3 GB of tools, and nobody who just wants to move an arm should
have to install those. The file has 214 kB. CI builds it again from the source and compares it byte by byte, so nobody has to
take our word for what is in it. Only 65 bytes of checksums may differ, because they depend on the folder it was built in.

**On Windows, ropaca refuses real arms.** The space bar and Ctrl+C have to stop an arm, also when something else goes wrong. Windows does
both in its own way, and our tests that stop a fake arm from a terminal can't run there. With Python 3.12, the clock is too coarse there as well:
it goes on in steps of 16 ms, and the control loop has 20 ms for all it does. A simulation can't hurt anyone, so that is allowed. An automatic test tries it on
GitHub's computers, and no person has used it on Windows yet.

**The flash tool stays outside.** Espressif's `esptool` puts programs on their chips, and it has the GPL as its licence. ropaca
is under Apache-2.0. So ropaca doesn't contain or import it. It is an extra that you install on purpose, `ropaca[flash]`, and
ropaca starts it as a program of its own.

**Setup goes through in one piece.** We had planned that it could be interrupted and continued. But each of its
steps needs the ones before it, somebody may have moved the arm meanwhile, and all of it takes ten minutes. The
camera and the first movement are commands of their own, because many people have no camera, and because each of
them can be repeated alone that way. Setup and calibration write to the servos directly and not through the
safety layer: they only switch motors off and store settings.

**A blank sheet of paper checks the setup.** We wanted to find a joint that counts backwards before a motor is
ever switched on. Putting the fingertips on the table was the first idea, but in simulation it missed 15 to
24% of such mistakes. Touching the four corners of a sheet of A4 or Letter paper found all of them, in 200
simulated setups for each of the first four joints. The wrist's roll is the exception, because it hardly
moves the fingertips: the sheet let 89 of 200 through. The checklist therefore asks for a look at it.

**Where a camera stands is learned by touching a printed sheet.** The arm touches five points of it, and
the camera sees the same sheet. That gives the camera's place and also corrects the joints' zero points. In
60 simulated setups the arm then missed a point by 0.9 mm in half of the cases, by less than 2.3 mm in 95%,
and by 5 mm in the worst one. One of the 60 isn't in these numbers, because ropaca refused it. Untested on
hardware. For the check at the end, someone touches one more point with the motors off. We had planned that the arm
hovers above it by itself. That would also show how much it hangs down under its own weight, but it would have
to move by itself before anyone knows that the calibration is right. The first trials with a cube show it too.
A sheet that was printed too small can't be noticed that
way, so ropaca asks for the length of a line on it. To repeat it: `uv run python tests/test_calibration.py 60 1000`.

**Real cameras need OpenCV, as an extra.** Webcams, the lens and the printed sheet are what it is good at. The
simulator and all robot skills still work without it. On a Mac, its packages need macOS 15.

**A coding agent can write robot skills with this SDK.** We want an agent skill that writes robot skills for
people who can't program, and tested first whether that can work. An agent that had only the guide wrote five of
them from one sentence each. In 100 simulated scenes that it had never seen, four worked every time and the
fifth 99 times. We had asked for three of five in 80 of 100, so we will build it. It also showed what the SDK
lacks: above all a step for putting something down. [All results and their limits](../experiments/skill-maker/README.md).

**ropaca judges every run, and only the first answer counts.** Robot skills name one of a few checks, which are part of
ropaca and have tests of their own: each has to say no to a robot skill that does nothing, and to a near miss. In a
simulation, the checks go by where things really are. So a robot skill that could ask, try something else and ask
again would do better there than on any real arm, which can't know. Whoever needs another check has to add it
to ropaca, with such tests.

**Someone agrees to the scenes and the check before a final test.** ropaca keeps a fingerprint of them: the check, the
region in which things are put, the options, and every file of the robot skill except `skill.py`, the README, the
licence and `clip.png`. If the fingerprint no longer fits, there is no final test. ropaca draws the seeds of a final test itself,
leaves out those that this robot skill has seen, allows three on each arm, and always lists all of them. Each set of options has scenes of its own, so someone agrees to each of them on its own. The scene
runs in a process of its own, and neither side can import the other. Without that, a change to the robot skill could
change its scene, and the robot skill's process would know where things are. All this is kept as plain files on the
user's computer. So it prevents mistakes and shortcuts, and no fraud.

**Fingers that press on something are no fault.** All other servos stop the arm when they report an overload. The
gripper's doesn't, because holding a cube is what overloads it.

**After a stop, a movement goes on from where it was told to be.** A stopped arm hangs a little below that, by at
most 3 degrees. If every new movement began at the place that the arm reports, it would sink a little with every
stop. If someone has moved the arm further than that, the movement begins where it really is.

**Success on a real arm unlocks full speed, and nothing else does.** A quarter of the speed is the limit until
exactly this robot skill has worked once on this arm, with the calibration that it has now. A run that failed, timed out
or crashed doesn't count. All trials of one test go at the same speed, so that nobody is surprised by the second.

**GitHub's Macs don't run the tests that need exact timing.** They stand still for a tenth of a second again and
again. Those tests run on GitHub's Linux machines, and on a Mac before every push.

**The longer steps are planned by ropaca, not by the robot skill.** Putting down, pushing, pressing and drawing each
need a way in, a way on and a way out, at angles that this arm can reach. A robot skill only says what goes where. Then
the same file works on arms whose hands have nothing in common, and no robot skill needs an angle or a finger's length.
What we want next is pouring. It needs cups and something to pour in the simulation, so it isn't there yet.

**Two fingers push better than one.** Pushed with one closed hand, a cube turns away. So the gripper opens a little,
and the cube lies against both fingers. While pushing and drawing, the wrist may not make a full turn, even if it gets to
its limit. If there is no way without that, ropaca says so before the arm moves.

**The arm takes simple ways first, and then detours.** It goes straight to a posture, or by way of its home pose. If
something is in the way both times, it tries up to 200 postures in between, picked at random but always the same ones, so that a run
can be repeated. That takes a second at most. A real path planner would find more ways. In 500 scenes with two cubes
each, one was left that needed it. And after its hand has come down somewhere, the arm can always go back up the same way.

**A pen's tip is what gets steered.** Far out, a small arm has to lean its hand. At 14 degrees, the tip of a pen that
sticks out 4 cm is a centimetre away from where the hand points. The arm stops at every corner of more than 30 degrees
and draws through all others. One clock for the whole line was tried first. Then every sharp corner slowed down all of
it, and a Kinova Gen3 lite needed a minute for a square.

**The simulation uses MuJoCo's `discrete` integrator.** With the one that is usually recommended, a cube slid 15 mm
through the fingers of the simulated Panda while the arm carried it. Its motors are strongly damped, and that integrator
works out the grip as if they weren't. A wrong success rate would have been the result, and in this case one that
was too low. Two more things in the models were weaker than in reality, and now aren't: hands that closed with
less than 10 newtons, and finger linkages that gave way as if they were made of rubber. All numbers in
[results.json](results.json) were measured again after that.

**The website is built with SvelteKit, but ships none of its scripts.** The server's content security policy forbids
inline scripts, and SvelteKit starts its pages with one. So `csr` is off: every page is finished HTML, and the few
things that need JavaScript are plain files. The policy stays as strict as it was. The cost is that Svelte components
can't react to anything in the browser.

**The guides on the website are the Markdown files of this repository.** Nothing is copied, so the two can't differ. Of raw
HTML in them, only pictures get through.

**The hash in the registry covers every file, also the README.** The one that ropaca keeps with each run leaves out
files that say nothing about how a robot skill works. But people read a README before they trust someone. Both are made by
the same function, and `__pycache__` is in neither, so an archive that contains it is refused.

**An archive is checked in memory, as a zip file.** `zipfile` never makes links, and ropaca writes each file itself. A `tar` file
can hold devices, links and headers of any size, and all of these would need a check of their own.

**`a/b` is a shared robot skill, and never a folder.** Otherwise a folder that someone has unpacked could stand for a skill that they
trust. A folder is `./a/b`.

**Published commits carry GitHub's address for the account, never the one in Git's settings.** People who press "yes" to a list of
files don't expect their own email address to go online with it.

**`ropaca publish` and `submit` have no `--yes`.** What was public once can't be taken back, so a person has to see it first. A script
or a coding agent can't agree for them.

**`ropaca submit` sends all tests, and a later one can only add to them.** Whoever could choose would send the good ones, often without
meaning to.

**Results name an arm by the hash of its files, and arms that others have described are in a folder of their own.** Anyone can call an arm
`so101`. A mark in the same file would be easy to miss for whoever counts the results later. So the two kinds don't lie next to each other.

**A robot skill may import Python, NumPy and its own files.** The spec that we began with had a lock file and an environment for each robot
skill. Nobody has needed that yet, so ropaca refuses lock files instead of ignoring them.

**The index is strict, and its version is in its address.** An older ropaca refuses a field that it doesn't know, because
that could be the one that says why not to install something. A new format gets a new address, and the old one stays. Only
`manifest` may have unknown fields, because they say nothing about whether something is safe to install.

**An entry has the whole `skill.yaml`, and no second copy of its description, license or tags.** Two copies could differ. The whole of it
also means that a new kind of requirement needs no new format of the index.

**The printed sheet may stay on the table, and then it shows where a moved camera is now.** At the end of `ropaca calibrate`, the camera's place
is known. So ropaca looks where that camera sees the sheet, and saves this with the camera's place in `calibration.yaml`: the middle of the sheet in
the arm's base frame, and how far it is turned. Before a real arm runs a robot skill that has to see, and in `ropaca doctor`, it looks again:

- **The sheet is where it was:** ropaca says nothing and goes on. It works out where the camera would be now, and compares how both places see the
  table around the middle of the picture. Up to 5 mm there count as nothing. The sheet alone isn't enough for that, because a camera that only came
  closer to it sees it in nearly the same place, and everything else not.
- **It isn't:** ropaca says by how much, and asks what was moved. It never takes over a new place by itself.
- **The camera doesn't see the sheet, or sees two, or too little of one:** ropaca goes on as if there were none, and says that nobody notices a moved
  camera like this. It needs 12 of the sheet's 20 corners. If it sees fewer, and those are clearly not where they were, it stops.

**A picture can't tell a moved sheet from a moved camera.** If the sheet is pushed to the left, the camera sees the same as if it had been pushed to the
right itself. If ropaca took the one for the other, the arm would miss everything by as far as the sheet was moved. So it says how far it would be for
each of them, and asks. Whoever doesn't know has to calibrate the camera again. Only if the camera is higher, lower or tilted, it can't have been the
sheet alone. Then ropaca asks whether the sheet still lies exactly where it was. After an answer it looks once more, because someone may have
put the camera back meanwhile. A new place also counts as a new calibration, so each robot skill is slow until it has worked once with it.
Two sheets far apart could tell which of them was moved. They need more room than a small arm's table has, so that waits until someone has tried
a real arm. What stays unnoticed: if the arm itself was moved, or the camera and the sheet together.

**After a move, the camera's place is about as exact as before.** In 60 simulated setups, with a lens that bends, noise and the sheet anywhere in the
picture, the camera was carried by 5, 10, 20 and 40 cm and aimed at the table again, not very exactly. Where the arm works, things were then 0.3 mm
off in half of the cases, less than 1.3 mm in 95%, and 3.3 mm in the worst of 4160. The mistakes of the calibration itself, which are larger, come on
top. From 32 of the 240 new places, the sheet couldn't be read well enough, mostly after 40 cm: 23 times ropaca only said that it doesn't see it, and
9 times it stopped. In 300 looks at a camera that nobody had touched, it never took it for a moved one, and it asked about all of 180 moved sheets.
Real paper isn't as flat, so all of this is untested on hardware. Things shouldn't lie on the sheet: `find` missed 42 of 175 cubes that lay on it or
touched it, and 4 of 185 that were further away. To repeat it: `uv run python tests/test_calibration.py 60 1000`.

**What the motors are told keeps all limits too, and not only what the arm should do.** An arm that hangs down is told to go a little further,
by up to 9 degrees. We used to check only the range of each joint for that, because the arm itself never gets that far. But it does if it
says something wrong about where it is. In a test with a fake arm whose reading was off by 5 degrees, the motors were told a posture with the hand in
the table. Now the target of the motors goes through the same checks as every command: speeds, space, table, the arm itself and a safe way to
stop. At the edge of its space there may be no room for all of the correction. Then the arm gets less of it, and in 525 movements of a fake arm it ended
up to 3.3 degrees from its place, where it was 2.3 before.

**On the way, the correction stays as it is.** The simulated WidowX draws lines with gaps, so we measured where its joints are while it draws a star.
Two things add up there. The weight pulls its shoulder and its elbow down, mostly by 1.4 degrees and by up to 1.8, depending on the posture. And
every joint follows 0.08 to 0.12 seconds late, which makes up to 7 degrees in a fast movement. The three others that we
measured hang down less in the simulation: the SO-101 by less than 0.1 degrees, and the ReactorX-200 and the Kinova Gen3 lite not at all, because
their simulated motors take the weight off. These two follow up to 0.04 and 0.08 seconds late. We tried to correct both, and kept neither:

- **The weight.** How hard it pulls in each posture follows from the arm's model. With that, less than 0.2 degrees of it were left. At the normal
  speed, the circle then worked in 20 of 20 trials and not in 0 of 20, but five other shapes in 0 of 3 and not in 3 of 3. The two errors had
  partly cancelled each other out, and now the delay was left alone. With `--speed 0.1`, all eight shapes worked, one more than before.
- **The delay.** The motors would have to be told where the arm should be a tenth of a second later. If ropaca knows the delay of each joint exactly,
  the pen is at most 1 mm too high or too low, and the star works. But the joints differ by 0.03 seconds, and if ropaca is wrong by that much, the pen is 3 to 5 mm
  off, which is worse than without. We let ropaca learn the delay in three ways, and none was exact enough, although a simulated arm says
  perfectly where it is. A real one says it late and roughly.

What helps is to draw slowly, and the next paragraph is about that. All of this is untested on hardware.

**An arm draws as slowly as it has to.** A robot skill that calls `draw` wants a line. How fast an arm can go and still stay on it, only ropaca can
find out, and it does so while the arm moves. In every tick, it looks where the arm says that it is. If the tip of the pen is more than 1 mm beside its
line, the arm goes slower, and stands still in the end. Once it is back, it speeds up again, up to the speed that was asked for. No number
for any arm is written down anywhere.

- **Beside the line counts, and not behind.** The WidowX is up to 14 mm behind while it draws, but nearly all of that is along the line and does no
  harm. A reading that comes late does none either, because the arm was on the line then too.
- **An arm that hangs down is corrected where it stands.** To go slowly doesn't help there. But as soon as the arm stands still, the safety layer
  corrects that, as it always did. So its rules didn't change, and ropaca doesn't need the weight from the arm's model.
- **It doesn't wait forever.** After 3 seconds it goes on, allows that much more, and says in the end that this arm couldn't stay on the line.
- **Rough readings are averaged** over a tenth of a second. If they came 0.1 seconds late and were 0.1 degrees rough, the simulated SO-101 took
  as long with this rule as without it. The WidowX still drew the star in 10 of 10 scenes.
- **Hobby servos don't say where they are.** So ropaca slows nothing down for them, and says that nobody knows how exact the line is.

In 10 new scenes each, at the normal speed, with the seconds for one run:

| Arm | Star, before | Star | Circle, before | Circle | Triangle, before | Triangle |
|---|---|---|---|---|---|---|
| SO-101 | 10 of 10, 21 s | 10 of 10, 21 s | 10 of 10, 20 s | 10 of 10, 20 s | 10 of 10, 15 s | 10 of 10, 15 s |
| ReactorX-200 | 10 of 10, 14 s | 10 of 10, 16 s | 10 of 10, 18 s | 10 of 10, 18 s | 10 of 10, 11 s | 10 of 10, 12 s |
| WidowX 250 S | 0 of 10, 14 s | 10 of 10, 22 s | 0 of 10, 14 s | 10 of 10, 19 s | 10 of 10, 12 s | 10 of 10, 17 s |
| ARX L5 | 0 of 10, 23 s | 10 of 10, 37 s | 0 of 10, 18 s | 10 of 10, 31 s | 10 of 10, 18 s | 10 of 10, 28 s |
| ViperX 300 S | 0 of 10, 17 s | **0 of 10**, 34 s | 0 of 10, 15 s | **0 of 10**, 37 s | 0 of 10, 14 s | 10 of 10, 27 s |

The table is always empty, so these scenes hardly differ, and 10 of 10 only says that the arm can do it. To repeat it:
`ropaca test draw-shape --shape star --arm wx250s --sim --trials 10 --seed 710000`, with 710100 for the circle and 710200 for the triangle.

We had written down beforehand that 9 of 10 would count as success, and the ViperX missed it. Its pen used to be up to 9 mm beside the star, and is 3.1 mm
beside it now, where 3 are allowed. With `--speed 0.1` it isn't better, 0 of 3. Its elbow has a lot of friction in the model. It sticks while the
shoulder is corrected already, and until it follows, the pen is further away than before. The weight from the arm's model changed little about that.
With `--speed 1`, no arm slows down like this, because the movement then uses all of its acceleration and leaves nothing for braking.

**Beside other things, the hand opens only a little.** After the camera had learned to tell cubes of one colour apart, the arms still lost 10
of 100 simulated games of tic-tac-toe on the Gen3 lite, the SO-101 and the Panda. The winner's row was crooked. We played the same games again and wrote down
everything that touched a cube. 80 times, in 32 of the games, the arm moved a cube that it wasn't carrying:

| How often | When |
|---|---|
| 38 | The hand opened to let go, and a finger pushed the cube beside it |
| 28 | The open hand came down around one cube, and a finger landed on another or pulled it along while it closed |
| 10 | The hand went up or on, and a finger still touched or held that other cube |
| 4 | The Panda's hand came too low on its way over the board |

It was never the arm, and the cubes themselves were put down well: of 663, none lay crooked. 7 of the 10 games were lost because of the fingers. The
squares are 6 cm apart, and wide open, the hand of a Gen3 lite or a Panda is 13 cm wide. ropaca only chose how to turn it, and always opened it all the
way. On a full board, no turn is free. Now it first looks for a turn in which the open hand has room, as before. If there is none, it opens by 12 mm
more than the thing is wide to let go of it, and comes down with 12 mm of room on each side to pick it up. It doesn't always do that, because the camera can be
off by a centimetre, and then a finger would land on the thing itself. In 120 new games on four arms, the hand moved such a cube 54 times
with the old code, and 9 times with the new one, all in 2 games of the Panda. The player won 112 of them before and 119 after.

**An arm that swings its elbow may take the way by its home pose.** That was the 4 times with the Panda. With seven joints it can hold its hand in the same place in many
ways. When it changes from one to another, the hand can come down in between, once to a centimetre above the table. If it would come more than 2 cm lower than at both ends
of the way, the arm now goes home first. That was so for 3 of 415 ways of the Panda, and for none of the 1331 of the two others. In one game it had swept
two cubes away, and `tic-tac-toe` gave up with "I can't move any red cube".

**The camera is off by the same for everything in a picture.** The 3 other games were lost without a knock. In simulation, ropaca doesn't know exactly
where the camera stands. So everything seems to be beside its real place: by 3.7 mm in half of the 100 games, and by 13 mm in the worst one. But that is
the same for all six cubes, within 1 mm in 95% of all looks and 2 mm in the worst one. Closing fingers push a cube into their middle, which makes up for a
part of it, and how much depends on how the hand is turned. So three cubes that were brought to three squares needn't be in line. The camera sees
that, although it can't tell where they are. `tic-tac-toe` now looks at the row in the end, and if it is crooked, puts the middle cube between the two others.
That isn't enough if the camera is very far off: it was 14 mm in the one new game that was still lost. We also tried to aim as far to the other side as the last
try was off. It lost a game that was won without it, because the hand had turned in between. ropaca could learn how far the camera is off, each time that
it has put something down. That would help all robot skills, and nobody has built it yet.

**A learned robot skill can know the hand instead of the joints, and then several arms can run the same file.** All of it is simulated and
untested on hardware. How well such a network does is in [the experiment](../experiments/any-picture/README.md).

*What it hears and says.* One picture and six numbers: where the middle between the fingers is (`x`, `y`, `z`, in metres in the base frame), the cosine
and sine of four times the hand's turn, and how far it is open. In the manifest, `quarter_turn`, `area` and `tested_on` are new:

```yaml
action: {space: ee, mode: absolute, frame: base, rotation: quarter_turn, rate_hz: 10, seconds: 20}
model: # without joint_units
  inputs:
    images: {front: observation.images.front}
    state: [x, y, z, turn_cos, turn_sin, gripper]
  outputs:
    action: [x, y, z, turn_cos, turn_sin, gripper]
trained_on:
  arms: [so101, rx200, wx250s, panda]
  episodes: 600
  simulated: true
  area: {x_mm: [60, 440], y_mm: [-320, 320]}
tested_on:
  another-arm: {trials: 100, successes: 62} # made up
```

- `quarter_turn` stands for a turn that looks the same again after 90 degrees. A number for that would have been a field that only 90 fits.
- `area` is the part of the table that the network knows. The place and the lens of the camera whose pictures it gets follow from that, by the rule by
  which ropaca places every simulated camera. So one line replaces a dozen numbers, and the simulated table has the right size too. A test guards the rule.
- `tested_on` only counts simulated trials. Results of real arms come from recorded runs and never from a manifest.

*What the matcher answers.* Learned on this kind of arm: it may run, as before. Never learned there, but in `tested_on`: it may run, and the number stands beside
it with "its author" and "only in simulation". Neither: it may run in simulation, and ropaca says that nobody has tested it there. No simulated number ever makes a skill more than "untested".

*What a real arm needs.* It learned on this kind of arm, or it worked in at least half of 20 or more simulated trials there, either its author's or the user's own. At first, ropaca refused every
other arm altogether, also in simulation. So nobody could have found out how it does on a new one. A real arm stays locked, because nobody can foresee what a network does: on paper, the ARX L5
fitted perfectly, and at first the network got the cube in 7 of 100 scenes.

*Where the picture is made.* In the runtime, by `perception/standard.py`: it hides the arm, turns the picture into the one from the standard place, and draws the same hand
for every arm. The worker gets a picture and numbers as before, and never hears which arm there is. `adapter.ByHand` turns the answers into joint angles with ropaca's own
kinematics. From there on they take the way of all others, through the same limits and the safety layer.

- A place that the arm can't reach: the hand goes as near as it can, and in the end ropaca says how often that happened.
- A jump: the arm moves as fast as it may, which gets counted too. The network looks again after its next actions.
- An arm that may only move its hand half as fast as those in the examples: it gets twice the time for the same way, and all time limits of the run grow along with that. Else it never
  gets to where the network believes it to be.
- An arm that hangs down: after every look, ropaca adds half of what the arm is still missing, up to the 9 degrees that the safety layer allows an arm to hang. The network goes on from where the
  hand is, so without this it gets further away with every look. The safety layer does the same, but only while an arm stands still, and one that a network moves hardly ever does.
- The end of the wrist: the hand takes another quarter turn before it gets there.
- A joint to spare: the arm drifts towards its home posture, or it would fold up.

*In simulation*, the table and the camera are those of the training, and not those that suit the arm. Else the result would say nothing about the number in `tested_on`.

*On a real arm*, nothing is new for people: "untested on hardware", the slow first run and `go`. Before that, ropaca says how far their camera is from the place that the
network knows. A camera that sees less than half of that picture is refused. The arm is hidden where it was when the picture was taken, because a picture is always a little old.
Making the network's picture took 0.14 to 0.25 seconds on a busy Mac. The arm stands still for that long as well, and ropaca doesn't count it yet when it warns about a slow model.

*What it can't do.* `ropaca finetune` refuses such a skill, and `ropaca record` only writes joint angles. The examples come from the experiment's scripts, which use the same code.
