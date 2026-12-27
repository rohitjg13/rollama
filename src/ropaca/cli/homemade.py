"""Sets up a homemade arm with hobby servos, step by step, with someone who has never done this.

Such an arm can't say where it is, so its servos have to be on while it is measured. Each joint is
turned with the arrow keys to places that a person can see: straight, and a right angle.
"""

import contextlib
import math
import threading
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime

import numpy as np
import typer
import yaml

from ropaca import APP_NAME, folders, library, own, template
from ropaca.calibration.touch import Mistaken
from ropaca.cli import flashing, keys, real, words
from ropaca.cli.steering import DOWN, LEFT, RIGHT, UP, Line, Steering
from ropaca.cli.wizard import FILES, choose, choose_port, lay_a_sheet, touch_corners
from ropaca.firmware import FirmwareArm, bare, servos_of
from ropaca.firmware.link import SILENCE
from ropaca.kinematics import Kinematics, plan
from ropaca.robot import Robot
from ropaca.runtime.controller import Controller
from ropaca.runtime.run import connected, switch_on
from ropaca.safety.obstacles import Obstacles
from ropaca.schemas import FileError
from ropaca.schemas.profile import PwmServo
from ropaca.template import GRIPPER, SHAPES, DoesNotFit, Measured, Sizes
from ropaca.types import Array

SPEED = 0.25
MEASURED = "measured "  # what the names of those answers begin with

# Hobby servos turn by 1 degree for about 11 microseconds, or 7 if they go further than half a turn.
# Outside of this, someone has mixed something up.
SENSIBLE_US = (4.0, 20.0)
# Degrees. An arm needs at least this much of a joint, or it was hardly turned at all.
SHORTEST = 20
# Those of an ESP32 that can move a servo. The board refuses all others, but only much later.
PINS = (4, 13, 14, 16, 17, 18, 19, 21, 22, 23, 25, 26, 27, 32, 33)
CHANNELS = range(16)
# For the servos' own middle, which is where they go first.
NUDGE_DEG = 10

BEFORE = f"""
Setting up a homemade arm: hobby servos on an ESP32 board. This takes about half an hour. {APP_NAME}
switches the servos on, and you turn each joint slowly with the arrow keys.

Nobody has tried this on a real arm yet. It is untested on hardware, so go through this list next to
it: {FILES}/docs/hardware-checklist-homemade.md

  - Fix the arm to the table, and clear away everything that it could hit.
  - The servos need a power supply of their own. The USB cable is too weak for them.
  - Have a switch in reach that cuts the servos' power. Without power, the arm falls down.
  - Put the computer and the switch a step away from the arm, where you see it from the side.
  - The arm can also fall when a program starts, because some boards restart then. So never have
    your hands under it.
  - Keep hands and faces away from it. A hobby servo can't say where it is, so it can jump when it
    is switched on. Never use the arm around children, or on people or animals.
  - The space bar stops it at once. So does Ctrl+C.

While you measure, {APP_NAME} doesn't know the arm's shape yet. It keeps every movement slow, but it
can't see that the arm is about to hit something. You have to watch that.

{APP_NAME} is not a certified safety system. Read this once: {FILES}/SAFETY.md
"""

DRAWING = """
Measure these with a ruler, and with the servos' power off. You can lay the arm down for that. An
axis is the middle of the screw that a joint turns around.

      fingertips  ---
                   |   D
           wrist  -o-
                   |   C
           elbow  -o-
                   |   B
        shoulder  -o-
                   |   A
           table  ---
"""
LENGTHS = {
    "shoulder": "A, from the table to the shoulder's axis",
    "upper": "B, from the shoulder's axis to the elbow's axis",
    "lower": "C, from the elbow's axis to the wrist's axis",
    "hand": "D, from the wrist's axis to the tips of the closed fingers",
    "thick": "how wide the arm is at its widest place, usually a servo, without the foot",
    "opening": "how far apart the fingertips are when the gripper is as wide open as it should go",
}
JOINTS = """
How many joints does the arm have, without the gripper?

  4  base, shoulder, elbow, wrist
  5  base, shoulder, elbow, wrist, and a hand that turns
  6  the same, and also a forearm that turns

The wrist tips the hand up and down. A hand that turns does it like one with a screwdriver.
"""
MIDDLE = """
Every servo is about to turn to the middle of its travel. If the arm was built with its servos in
the middle, it stands about straight up then, with the gripper half open. Only the hand should lean
forward by 30 to 45 degrees, or else it often can't bend far enough to point straight down.

If the arm isn't built like that yet, take its parts off the servos now, with the power off. Go on
until all servos are in the middle, and end this with Ctrl+C. Then switch the power off, screw the
parts on in that pose, and begin again.

Otherwise switch the servos' power off, and bring the arm into that pose by hand. If it doesn't stay
there by itself, lean it on something soft, such as a rolled towel. Switch the power on again, and
step back. The servos switch on one after another. Each one can jump, so keep your hands and face
away.
"""
HOLDS = (
    "If the arm still holds itself, switch off its servos' power. It falls down then, so keep your "
    "hands away.\nBefore you switch the power on again, unplug the USB cable once. Or else all "
    "servos jump back at once."
)
KEPT = f"What you have measured is kept, and the next `{APP_NAME} setup` can go on from there."

# What a joint looks like at 0, and which way it turns from there. The arm leans forward by the time
# the last three are measured, or nobody could see them.
AT_ZERO = {
    "base": "the arm leans straight ahead, to where the sheet of paper will lie later",
    "shoulder": "the upper arm stands straight up",
    "elbow": "the forearm is in one line with the upper arm",
    "forearm": "the wrist can only bend up and down, not to the sides",
    "wrist": "the hand is in one line with the forearm",
    "hand": "the two fingers are side by side, at the same height",
}
WAYS = {
    "base": ("to the left, as seen from behind the arm", "to the right"),
    "bend": ("forward", "backward"),
    "turn": ("clockwise", "anticlockwise"),
}
ALL_JOINTS = """
From now on, the keys move all joints. A number chooses one, and left and right turn it:
"""
ORDER = ("shoulder", "elbow", "wrist", "base", "forearm", "hand")
LEAN = 45

AFTER = f"""
{{name}} is set up. When you are ready, in this order:

  {APP_NAME} doctor      checks it once more
  {APP_NAME} control     moves it with the keyboard, slowly
  {APP_NAME} run wave    runs the first robot skill
  {APP_NAME} calibrate   finds out where a camera stands, for robot skills that have to see

From now on, `run` and `test` move this arm. With --sim they go on using a simulated one.

Its servos can't say where they are. So a limp arm has to be brought to its home pose by hand before
each start, or else it jumps there. Its hand is about {{high:.0f}} cm above the table then, and
{{far:.0f}} cm in front of its base. `{APP_NAME} control --sim` shows it.
"""
DRAWN = f"""Its model is drawn from your measurements, in {{folder}}
To share it with others who have the same arm: `{APP_NAME} profile export`
"""


@dataclass(frozen=True)
class Servo:
    """How one servo is mounted: its pulse with the joint at 0, and the change for each degree."""

    zero: float
    per_deg: float
    ends: tuple[int, int]  # in degrees

    def pulse(self, degrees: float) -> float:
        return self.zero + self.per_deg * degrees


def setup(name: str | None, given: Robot | None, port: str | None, stop: threading.Event) -> None:
    """If the arm called `name` has a profile already, that is `given`, and only its servos have to
    be measured. Raises OSError, ValueError, FileError, Refused or SafetyStop, with a sentence for
    the user."""
    typer.echo(BEFORE)
    keys.ask("Press Enter once all of that is done.")
    answers = Answers()
    name = name or ask_for_a_name(answers)
    port = port or choose_port("board")
    _has_firmware(port)
    lengths: dict[str, float] = {}
    if given:
        kinds = SHAPES[len(given.profile.joints)]
        parts = [*kinds, GRIPPER]
        actuators = _wired(parts, given)
    else:
        typer.echo(JOINTS)
        kinds = SHAPES[int(answers.one_of("joints", "How many?", [str(count) for count in SHAPES]))]
        parts = [*kinds, GRIPPER]
        typer.echo(DRAWING)
        lengths = {key: answers.number(key, f"{text}, in mm:") for key, text in LENGTHS.items()}
        actuators = _wiring(parts, answers)
    answers.about(f"{name}: {actuators}")

    real.make_limp(port, [PwmServo.model_validate(actuator) for actuator in actuators])
    typer.echo(MIDDLE)
    real.ask_to_begin()
    with Bench(parts, actuators, port, stop).on() as bench:
        bench.find(parts, answers)
        if given and not bench.as_planned:
            raise words.stop(
                "Then some plugs are in the wrong places. Switch the servos' power off, plug them "
                "in as in the list above, and begin again.",
                words.HARDWARE,
            )
        servos = _measure_all(bench, kinds, answers)
        closed, opened = _measure_gripper(bench, answers)
        whole = given or _draw(name, lengths, bench, servos, (closed, opened))
        _reaches_home(whole, servos)
        calibration = own.Calibration(
            arm_model=whole.profile.model,
            made=datetime.now(UTC),
            zeros={joint: round(servos[joint].zero) for joint in kinds},
            us_per_deg={joint: round(servos[joint].per_deg, 4) for joint in kinds},
            gripper_closed=round(closed),
            gripper_open=round(opened),
            ends_deg={joint: servos[joint].ends for joint in kinds},
        )
        robot = calibration.fit(whole)[0]  # it may turn less far than others of its type
        look = f"`{APP_NAME} control --sim --arm {name}` in another terminal shows it."
        seen = _show_home(bench, robot, servos, closed, look)
        bench.lay_down()

    arm = WithKeys(robot, port, calibration, stop, "you have just seen it." if seen else look)

    def touch(corner: str) -> Array:
        typer.echo(
            f"\nBring the closed fingertips to {corner}, so that they just touch the paper, and "
            "press Enter.\nLift the hand before you go on to the next corner."
        )
        return arm.touch()

    corners = lay_a_sheet(robot)
    try:
        with arm.touching():
            found = touch_corners(robot, corners, touch)
    except Mistaken as error:
        assert error.joint is not None  # noqa: S101 - it only gets here because of a joint
        joint = [*kinds][error.joint]
        answers.forget(joint)
        raise words.stop(
            f"\n{error}\nNothing was saved. Begin again: the next `{APP_NAME} setup` measures the "
            f"{joint} anew, and\nremembers the rest. {HOLDS}",
            words.HARDWARE,
        ) from None
    calibration = calibration.shifted(arm.zeros(found.shift), found.shift)
    try:
        calibration.backend(whole, port)
    except FileError:
        raise words.stop(
            "\nThe joints were so far off that the arm couldn't get to its home pose. Nothing was "
            "saved. Measure the\nlengths and the joints again.",
            words.HARDWARE,
        ) from None
    own.save(calibration)
    own.save(own.Config(arm=name, port=port, cameras={}))
    worst = max(found.errors_mm.values())
    typer.echo(f"\nAt the corners, the fingertips are at most {worst:.0f} mm off.")
    home = Kinematics(robot).tool(robot.home).position
    typer.echo(AFTER.format(name=robot.profile.display_name, high=100 * home[2], far=100 * home[0]))
    if not given:
        typer.echo(DRAWN.format(folder=robot.file.parent))


def _draw(
    name: str,
    lengths: Mapping[str, float],
    bench: "Bench",
    servos: Mapping[str, Servo],
    gripper: tuple[float, float],
) -> Robot:
    closed, opened = gripper
    joints = SHAPES[len(servos)]  # they were measured in another order
    version = forget_the_old_one(name)
    arm = Measured(
        name=name,
        display_name=name,
        sizes=Sizes(**lengths),
        actuators=[bench.actuator(part, servos.get(part)) for part in (*joints, GRIPPER)],
        ends_deg={joint: servos[joint].ends for joint in joints},
        gripper_deg=(bench.degrees(closed), bench.degrees(opened)),
        version=version,
    )
    try:
        return template.draw(library.own_arms() / name, arm)
    except DoesNotFit as error:
        raise words.stop(f"\n{error}", words.NOT_COMPATIBLE) from None


def forget_the_old_one(name: str) -> int:
    """What was measured or tried with another arm of this name says nothing about this one. Returns
    the version of the new one."""
    version = 1
    with contextlib.suppress(FileError, library.NotFound):
        version = library.arm(name).profile.major_version
    with contextlib.suppress(FileError):
        if (old := own.calibration()) and old.arm_model == name:
            own.calibration_file().unlink()
            version += 1  # it may have moved, and those runs don't count for this one
    return version


def _reaches_home(robot: Robot, servos: Mapping[str, Servo]) -> None:
    for joint in robot.profile.joints:
        low, high = servos[joint.name].ends
        if not low <= joint.home_deg <= high:
            raise words.stop(
                f"\nFor its home pose, this arm needs its {joint.name} at {joint.home_deg:.0f} "
                f"degrees, and yours only goes from {low}\nto {high}. Switch the power off, take "
                "the part off that servo, screw it on again so that it\ngets there, and measure "
                "that joint again.",
                words.NOT_COMPATIBLE,
            )


# --- What only its owner knows --------------------------------------------------------------------


class Answers:
    """What was typed. If someone has to begin again, Enter is enough for all that is still true."""

    def __init__(self) -> None:
        self._file = folders.data() / "setup.yaml"
        self._old: dict[str, str] = {}
        with contextlib.suppress(OSError, yaml.YAMLError):
            old = yaml.safe_load(self._file.read_text(encoding="utf-8"))
            self._old = {str(key): str(value) for key, value in dict(old or {}).items()}

    def ask(self, key: str, question: str, usual: str = "") -> str:
        usual = self._old.get(key, usual)
        said = keys.ask(f"{question} [{usual}]" if usual else question).strip() or usual
        self._keep(key, said)
        return said

    def number(self, key: str, question: str) -> float:
        while True:
            said = self.ask(key, question).lower().removesuffix("mm").replace(",", ".")
            with contextlib.suppress(ValueError):
                if 5 <= (value := float(said)) <= 1000:
                    return value
            typer.echo("That has to be a number of millimetres, from 5 to 1000.")

    def one_of(self, key: str, question: str, choices: Sequence[str]) -> str:
        while (said := self.ask(key, f"{question} {'/'.join(choices)}")) not in choices:
            typer.echo(f"It has to be one of these: {', '.join(choices)}.")
        return said

    def about(self, arm: str) -> None:
        """What was measured on another arm, or with other plugs, says nothing about this one."""
        if self._old.get("about") != arm:
            self._old = {k: v for k, v in self._old.items() if not k.startswith(MEASURED)}
            self._keep("about", arm)

    def measured(self, key: str, *numbers: float) -> None:
        self._keep(MEASURED + key, " ".join(map(str, numbers)))

    def before(self, key: str, question: str) -> list[float]:
        """What was measured the last time, if that is still right. Or else nothing."""
        numbers = [float(each) for each in self._old.get(MEASURED + key, "").split()]
        if numbers and choose(f"\n{question}", ["yes", "no"]) == "yes":
            return numbers
        return []

    def forget(self, key: str) -> None:
        """It was measured wrong."""
        self._keep(MEASURED + key, "")

    def _keep(self, key: str, said: str) -> None:
        self._old[key] = said
        folders.write(self._file, yaml.safe_dump(self._old))


def ask_for_a_name(answers: Answers) -> str:
    """A new one, that also works as the name of a folder."""
    while True:
        said = answers.ask("name", "\nWhat do you want to call the arm?", "my-arm").lower()
        name = "-".join("".join(c if c.isascii() and c.isalnum() else " " for c in said).split())
        mine = (library.own_arms() / name).is_dir()
        if not name or not name[0].isalpha() or len(name) > 40:
            typer.echo("Use a short name that begins with a letter, such as my-arm.")
        elif not mine and name in library.arms():
            typer.echo(f"{APP_NAME} comes with an arm called {name}. Choose another name.")
        elif not mine or choose(f"Replace the {name} that is here?", ["yes", "no"]) == "yes":
            return name


def _has_firmware(port: str) -> None:
    """Raises OSError if the board doesn't have our program in the end."""
    if flashing.version(port):
        return
    typer.echo(f"\nThe board doesn't answer. A new one needs {APP_NAME}'s program first.")
    if choose("Put it on the board now?", ["yes", "no"]) == "no":
        raise OSError(SILENCE)
    flashing.flash(port, yes=False)


def _wired(parts: Sequence[str], robot: Robot) -> list[Mapping[str, object]]:
    """As its profile says, because that is a part of what an arm is."""
    typer.echo(f"\n{robot.profile.display_name} has its servos plugged in like this:\n")
    actuators: list[Mapping[str, object]] = []
    for part, servo in zip(parts, servos_of(robot), strict=True):
        place = f"pin {servo.pin}" if servo.channel is None else f"channel {servo.channel}"
        typer.echo(f"  {part:<10}{place}")
        actuators.append(servo.model_dump(exclude_none=True))
    keys.ask("\nPress Enter if yours are the same.")
    return actuators


def _wiring(parts: Sequence[str], answers: Answers) -> list[Mapping[str, object]]:
    typer.echo(
        f"\nWhere are the servos plugged in? {FILES}/docs/wiring.md shows both ways.\n\n"
        "  board    on a servo board with the chip PCA9685\n"
        "  pins     directly on pins of the ESP32"
    )
    kind = answers.one_of("wiring", "Which one?", ["board", "pins"])
    word, key = ("channels", "channel") if kind == "board" else ("pins", "pin")
    there = CHANNELS if kind == "board" else PINS
    usual = there if kind == "board" else (13, 14, 25, 26, 27, 32, 33)
    typer.echo(f"\nThe {word}, in this order: {', '.join(parts)}.")
    while True:
        said = answers.ask(word, f"{len(parts)} numbers:", " ".join(map(str, usual[: len(parts)])))
        numbers = [int(each) for each in said.replace(",", " ").split() if each.isdecimal()]
        if len(set(numbers) & set(there)) == len(numbers) == len(parts):
            return [{"type": "pwm_servo", key: number} for number in numbers]
        typer.echo(
            f"It takes {len(parts)} different numbers with spaces between them, and only these "
            f"{word} work:\n{', '.join(map(str, there))}."
        )


# --- The servos -----------------------------------------------------------------------------------


class Bench:
    """An arm with its servos on, that is turned with the arrow keys while it is measured."""

    def __init__(
        self,
        parts: Sequence[str],
        actuators: Sequence[Mapping[str, object]],
        port: str,
        stop: threading.Event,
        ends: Sequence[tuple[float, float]] = (),
        start: Sequence[float] = (),
    ) -> None:
        """`ends` and `start` are for an arm that was measured before, see `bare.stand_in`."""
        self._parts, self._actuators, self._stop, self._port = parts, actuators, stop, port
        self._robot, self._fits = bare.stand_in(parts, actuators, ends, start)
        low, high = self._fits.closed, self._fits.open
        self._opening = (start[-1] - low) / (high - low) if start else 0.5
        self._kinematics = Kinematics(self._robot)
        self._place = {part: i for i, part in enumerate(parts)}  # which servo moves what
        self._line = Line()

    @contextlib.contextmanager
    def on(self) -> Iterator["Bench"]:
        """Raises Refused, SafetyStop, OSError or ValueError."""
        backend = FirmwareArm(self._robot, self._port, self._fits, opening=self._opening)
        try:
            with (
                connected(backend, self._robot, SPEED, self._line.say) as self._safety,
                real.reachable(f"{APP_NAME} setup", self._safety, self._stop),
            ):
                with self._space_stops_it():
                    switch_on(self._safety, self._stop, self._line.say)
                with Controller(
                    self._safety,
                    live=True,
                    limit=math.inf,
                    stop=self._stop,
                    on_tick=lambda *_: None,
                ) as self._controller:
                    typer.echo("\nThe servos hold the arm now. Keep your hands off it.")
                    keys.ask(
                        "If it leans on something, pull that out from the side, without touching "
                        "the arm. Then press Enter."
                    )
                    yield self
        except typer.Exit:  # and someone has said why
            typer.echo(HOLDS)
            raise

    def _space_stops_it(self) -> contextlib.AbstractContextManager[None]:
        return keys.pressed(lambda key: self._stop.set() if key == " " else None)

    def lay_down(self) -> None:
        typer.echo(real.IT_FALLS)
        keys.ask("Press Enter.")
        self._safety.stop("release")

    # --- Which servo is which ---

    @property
    def as_planned(self) -> bool:
        """Whether each servo moves what it was meant for."""
        return all(self._place[part] == i for i, part in enumerate(self._parts))

    def find(self, parts: Sequence[str], answers: Answers) -> None:
        question = "The last time, you saw which servo moves what. Are all plugs still the same?"
        if before := answers.before("places", question):
            self._place = dict(zip(parts, map(int, before), strict=True))
            return
        typer.echo("\nNow each servo turns a little, to see whether it moves the right part.")
        found: dict[str, int] = {}
        while len(found) < len(parts):
            for i, part in enumerate(parts):
                if i in found.values():
                    continue
                where = " ".join(map(str, list(self._actuators[i].items())[-1]))
                keys.ask(f"\nThe servo on {where}, probably the {part}. Watch, and press Enter.")
                self._nudge(i)
                said = choose("What moved?", [*parts, "nothing"])
                if said == "nothing":
                    typer.echo(
                        "Then its plug may be loose or the wrong way round. To change that, end "
                        "this with Ctrl+C\nand switch the power off first."
                    )
                elif said in found:
                    typer.echo(f"Another servo moved the {said} before. Both have to go again.")
                    del found[said]
                else:
                    found[said] = i
        self._place = found
        answers.measured("places", *(found[part] for part in parts))

    def _nudge(self, i: int) -> None:
        """A little one way, a little the other way, and back."""
        pulses = self._now()
        away = np.zeros(len(pulses))
        away[i] = NUDGE_DEG * self._scale(i)
        for step in (away, -away, 0 * away):
            self._go(pulses + step)

    # --- Moving it ---

    def turn(self, part: str) -> float:
        """Someone turns this part, and presses Enter. Returns the pulse that it gets then."""
        i = self._place[part]
        self._steer(None if i == len(self._robot.joints) else i, part)
        return float(self._now()[i])

    def turn_all(self) -> dict[str, float]:
        """The same with all joints. Returns the pulse of every part."""
        self._steer(None, "")
        return self.pulses()

    def pulses(self) -> dict[str, float]:
        now = self._now()
        return {part: float(now[i]) for part, i in self._place.items()}

    def move(self, pulses: Mapping[str, float]) -> None:
        """By itself, slowly. Parts that aren't mentioned stay."""
        there = self._now()
        for part, pulse in pulses.items():
            there[self._place[part]] = pulse
        self._go(there)

    def angles(self, zeros: Mapping[str, float], per_deg: Mapping[str, float]) -> Array:
        """How these joints stand, in radians."""
        now = self.pulses()
        return np.radians([(now[joint] - zeros[joint]) / per_deg[joint] for joint in zeros])

    def _go(self, there: Array) -> None:
        here = self._controller.sent
        joints = (there[:-1] - self._fits.zeros) / self._fits.per_radian
        opening = (there[-1] - self._fits.closed) / (self._fits.open - self._fits.closed)
        with self._space_stops_it():
            self._controller.follow(plan(self._kinematics, [here.joints, joints], SPEED))
            self._controller.grip(opening, self._robot.profile.gripper.seconds_to_close / SPEED)

    def _steer(self, joint: int | None, part: str) -> None:
        """Until someone presses Enter. With a `part`, the keys only move that one."""
        keys.forget()  # an Enter from before would end this at once
        steering, enter = Steering(self._robot), threading.Event()
        # In the order of the arm, wherever each servo is plugged in.
        joints = [self._place[name] for name in self._parts if name != GRIPPER]
        steering.joint = joints[0] if joint is None else joint
        fingers = {LEFT: DOWN, RIGHT: UP} if part and joint is None else {}

        def key(pressed: str) -> None:
            if pressed == " ":
                self._stop.set()
            elif pressed in ("\r", "\n"):
                enter.set()
            elif pressed in (LEFT, RIGHT):
                steering.press(fingers.get(pressed, pressed))
            elif not part and pressed == "\t":
                steering.joint = joints[(joints.index(steering.joint) + 1) % len(joints)]
            elif not part and pressed.isdecimal() and 1 <= int(pressed) <= len(joints):
                steering.joint = joints[int(pressed) - 1]

        def goes_on() -> bool:
            i = len(self._robot.joints) if fingers else steering.joint
            name = next(name for name, place in self._place.items() if place == i)
            self._line.show(f"  {name:<10}{self._now()[i]:6.0f} µs")
            return not (enter.is_set() and steering.resting)

        with keys.pressed(key):
            self._controller.steer(steering.step, goes_on)
        self._controller.wait(0)  # from now on it stands still
        self._line.end()

    def _now(self) -> Array:
        return bare.pulses(self._robot, self._fits, self._controller.sent)

    # --- What the servos are ---

    def _servo(self, i: int) -> PwmServo:
        return PwmServo.model_validate(self._actuators[i])

    def _scale(self, i: int) -> float:
        shortest, longest = self._servo(i).pulse_us
        return (longest - shortest) / bare.TRAVEL_DEG

    def degrees(self, gripper: float) -> float:
        """How the gripper's servo stands with this pulse. Its travel is a guess."""
        i = self._place[GRIPPER]
        return round((gripper - self._servo(i).pulse_us[0]) / self._scale(i), 1)

    def actuator(self, part: str, servo: Servo | None) -> dict[str, object]:
        i = self._place[part]
        shortest, longest = self._servo(i).pulse_us
        travel = math.ceil((longest - shortest) / abs(servo.per_deg)) if servo else bare.TRAVEL_DEG
        return {**self._actuators[i], "travel_deg": travel}


class WithKeys:
    """An arm that was measured before, and that someone moves with the keys to touch things. It is
    only on meanwhile, so that nobody has to reach under it while it has power."""

    def __init__(
        self,
        robot: Robot,
        port: str,
        before: own.Calibration,
        stop: threading.Event,
        shown: str = real.SHOWN,
    ) -> None:
        """`shown` says how to find out what the arm's home pose is."""
        self.robot, self._port, self._before, self._stop = robot, port, before, stop
        self._shown = shown
        real.make_limp(port, servos_of(robot))

    @contextlib.contextmanager
    def touching(self) -> Iterator[None]:
        joints, before = self.robot.profile.joints, self._before

        def pulse(joint: str, degrees: float) -> float:
            return before.zeros[joint] + before.us_per_deg[joint] * degrees

        ends = [
            (pulse(joint.name, joint.limits_deg[0]), pulse(joint.name, joint.limits_deg[1]))
            for joint in joints
        ]
        actuators = [servo.model_dump(exclude_none=True) for servo in servos_of(self.robot)]
        self._bench = Bench(
            [*(joint.name for joint in joints), GRIPPER],
            actuators,
            self._port,
            self._stop,
            [*ends, (before.gripper_closed, before.gripper_open)],
            [*(pulse(joint.name, joint.home_deg) for joint in joints), before.gripper_open],
        )
        typer.echo("\n" + real.STAY_AWAY.format(shown=self._shown))
        real.ask_to_begin()
        with self._bench.on():
            typer.echo("\nThe gripper closes by itself now.")
            self._bench.move({GRIPPER: before.gripper_closed})
            typer.echo(ALL_JOINTS)
            for number, joint in enumerate(joints, 1):
                typer.echo(f"  {number}  the {joint.name.replace('_', ' ')}")
            yield
            typer.echo("\nBring the arm to one side of the sheet, and press Enter.")
            self._bench.turn_all()
            self._bench.lay_down()

    def touch(self) -> Array:
        self._bench.turn_all()
        return self._bench.angles(self._before.zeros, self._before.us_per_deg)

    def zeros(self, shift: Array) -> list[int]:
        scales = self._before.us_per_deg
        return [
            round(zero - scales[joint] * math.degrees(more))
            for (joint, zero), more in zip(self._before.zeros.items(), shift, strict=True)
        ]

    def save(self, after: own.Calibration) -> None:
        """Hobby servos don't remember anything."""


# --- Measuring ------------------------------------------------------------------------------------


def _measure_all(bench: Bench, kinds: Mapping[str, str], answers: Answers) -> dict[str, Servo]:
    typer.echo(
        "\nNow each joint is measured. Hold the left or right arrow key to turn it, and let go to "
        "stop. A tap\nis a small step. If something is about to collide, let go of the key. The "
        "number beside it is how long\nthe pulse is that tells the servo where to go, in "
        "millionths of a second (µs)."
    )
    servos: dict[str, Servo] = {}
    for joint in ORDER:
        if joint == "base":
            typer.echo("\nThe shoulder leans the arm forward by itself now. Watch it.")
            keys.ask("Press Enter.")
            shoulder = servos["shoulder"]
            bench.move({"shoulder": shoulder.pulse(min(LEAN, shoulder.ends[1]))})
        if joint not in kinds:
            continue
        question = f"The {joint} was measured the last time. Is that still right?"
        if before := answers.before(joint, question):
            zero, per_deg, low, high = before
            servos[joint] = Servo(zero, per_deg, (round(low), round(high)))
            typer.echo(f"The {joint} turns to 0 degrees by itself now.")
            bench.move({joint: zero})
        else:
            servo = servos[joint] = _measure(bench, joint, kinds[joint])
            answers.measured(joint, servo.zero, servo.per_deg, *servo.ends)
    return servos


def _measure(bench: Bench, joint: str, kind: str) -> Servo:
    ways = WAYS.get(joint, WAYS[kind])
    choices = {
        str(i): (angle, f"{abs(angle)} degrees {ways[angle < 0]}")
        for i, angle in enumerate((90, 45, -90, -45), 1)
    }
    while True:
        typer.echo(f"\nThe {joint}. Turn it until {AT_ZERO[joint]}, and press Enter.")
        zero = bench.turn(joint)
        typer.echo("\nNext, an angle that you can check with the corner of a sheet of paper:\n")
        for number, (_, text) in choices.items():
            typer.echo(f"  {number}  {text}")
        if kind == "turn" and joint != "base":
            typer.echo("\nClockwise is as seen from behind the arm, looking along it.")
        typer.echo(
            "\n45 degrees is the corner folded in half. Take 90 if the joint gets there. Hold the "
            "corner up before\nyour eye and look past it, from a step away. Keep your hands away "
            "from the arm."
        )
        angle, text = choices[choose("Which one?", list(choices))]
        typer.echo(f"\nTurn the {joint} by {text}, and press Enter.")
        per_deg = (bench.turn(joint) - zero) / angle
        if not SENSIBLE_US[0] <= abs(per_deg) <= SENSIBLE_US[1]:
            typer.echo(
                f"\nThat can't be right: the pulse changed by {abs(per_deg):.1f} µs for each "
                "degree, and hobby servos\nneed 7 to 11. Do this joint again."
            )
            continue
        ends = [0.0, float(angle)]
        for way in ("one way", "the other way"):
            typer.echo(
                f"\nNow turn it {way} as far as it may ever go, and press Enter. Stop before it "
                "touches anything,\npulls on a cable or starts to hum."
            )
            ends.append((bench.turn(joint) - zero) / per_deg)
        low, high = math.ceil(min(ends) - 0.01), math.floor(max(ends) + 0.01)
        if high - low >= SHORTEST:
            break
        typer.echo(f"\nThat is only {high - low} degrees. Do this joint again.")
    typer.echo(f"\nThe {joint} goes from {low} to {high} degrees. It turns back by itself now.")
    servo = Servo(zero, per_deg, (low, high))
    bench.move({joint: servo.pulse(0)})
    return servo


def _measure_gripper(bench: Bench, answers: Answers) -> tuple[float, float]:
    """The pulses that close and open it."""
    if before := answers.before(
        GRIPPER, "The gripper was measured the last time. Is that still right?"
    ):
        closed, opened = before
        typer.echo("It opens by itself now.")
        bench.move({GRIPPER: opened})
        return closed, opened
    while True:
        typer.echo(
            "\nThe gripper. Close it until the fingers just touch, and press Enter. If they press "
            "against each\nother, its servo gets hot."
        )
        closed = bench.turn(GRIPPER)
        typer.echo("\nOpen it as wide as it should go, as when you measured it, and press Enter.")
        opened = bench.turn(GRIPPER)
        if abs(opened - closed) >= SENSIBLE_US[0] * SHORTEST:
            answers.measured(GRIPPER, closed, opened)
            return closed, opened
        typer.echo("\nThe gripper has hardly moved. Do it again.")


def _show_home(
    bench: Bench, robot: Robot, servos: Mapping[str, Servo], closed: float, look: str
) -> bool:
    """Someone has to bring the arm there by hand from now on, so they have to see it once. Returns
    whether they have, and says how to `look` at it otherwise."""
    joints = [joint.name for joint in robot.profile.joints]
    typer.echo(
        "\nNow the arm closes its gripper and goes to its home pose by itself, slowly: the hand in "
        "front of it,\npointing down. Look at it well, because the arm always has to start from "
        "there. The space bar\nstops it."
    )
    keys.ask("Clear the space in front of it, and press Enter.")
    bench.move({GRIPPER: closed})
    now = bench.angles(
        {joint: servos[joint].zero for joint in joints},
        {joint: servos[joint].per_deg for joint in joints},
    )
    obstacles = Obstacles(robot)
    way = np.linspace(now, robot.home, 100)
    if why := next((why for pose in way if (why := obstacles(pose, 0))), None):
        typer.echo(
            f"It can't go straight there, because {why}. So you will put it there by hand.\n{look}"
        )
        return False
    home = zip(joints, np.degrees(robot.home), strict=True)
    bench.move({joint: servos[joint].pulse(degrees) for joint, degrees in home})
    typer.echo("This is its home pose.")
    return True
