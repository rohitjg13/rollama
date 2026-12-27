"""`ropaca setup` for an arm that nobody has measured, with someone who looks at it and turns it."""

import math
import time
from collections.abc import Callable, Iterator
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pytest
import typer
import yaml

from boards import FakeBoard
from conftest import at_a_port
from ropaca import frames, library, own, template
from ropaca.cli import homemade
from ropaca.firmware import link
from ropaca.firmware.messages import ERROR, Kind, Output, configure
from ropaca.kinematics import Kinematics
from ropaca.protocol import Pose
from ropaca.template import SHAPES, Measured, Sizes
from servos import SlowClock
from terminal import Terminal
from test_wizard import A4

pytestmark = pytest.mark.usefixtures("home")

LEFT, RIGHT = "\x1b[D", "\x1b[C"
SIZES = {"A": 95, "B": 140, "C": 130, "D": 130, "wide": 44, "far apart": 50}
JOINTS = list(SHAPES[5])
# How this arm was built: each joint's channel, its pulse at 0, and microseconds for each degree.
MOUNTED = {
    "base": (0, 1480.0, 11.0),
    "shoulder": (2, 1530.0, -11.2),  # it and the next one are plugged in the wrong way round
    "elbow": (1, 1100.0, 11.1),
    "wrist": (3, 1050.0, 10.9),
    "hand": (4, 1510.0, -11.0),
}
ENDS = {
    "base": (-85, 88),
    "shoulder": (-60, 82),
    "elbow": (-40, 120),
    "wrist": (-30, 121),
    "hand": (-88, 87),
}
CLOSED, OPEN = 1900.0, 1200.0
# Degrees. A person stops up to 15 microseconds before an end (1.4), and is up to 4 off at 0 (0.4)
# and at both places that show the scale (1.4 at the far end). The result is rounded towards 0 (1).
ROUGHLY = 4.5

# This arm is eight times as fast as a real one, and nobody has to get out of its way. A tap still
# turns a joint by about as much.
FAST = """
from ropaca.cli import steering
from ropaca.firmware import bare
from ropaca.runtime import run
bare.SPEED_DPS, bare.ACCEL_DPS2 = 480, 960
steering.TAP, steering.HOLD, run.WARNING = 0.02, 0.05, 0.3
"""
# With a key held down, it is this many microseconds longer a second, once it has gained speed.
FULL_SPEED, GAINING = 1320, 0.25


class Person:
    """Knows how the arm looks, but nothing about pulses."""

    def __init__(self, board: FakeBoard, terminal: Terminal) -> None:
        self.board, self.terminal = board, terminal

    def answer(self, question: str, answer: str = "", seconds: float = 30) -> None:
        self.terminal.until(question, seconds)
        self.terminal.shown = ""
        time.sleep(0.05)
        self.terminal.type(f"{answer}\n")

    def steers(self, question: str) -> None:
        """Until the keys work after this. Those that were pressed before don't count."""
        self.terminal.until(question, then="µs")

    def turn(self, output: int, to: float, off_by: float = 4) -> None:
        """Hold the key that brings the servo there, and tap it in the end."""
        begun = time.monotonic()
        while abs(off := to - self.board.pulse(output)) > off_by:
            part = min(1, (time.monotonic() - begun) / GAINING)  # of its full speed
            if abs(off) < FULL_SPEED * part * (0.05 + part * GAINING / 2):
                break
            self.press(off, begun)
            time.sleep(0.015)
        self.wait(output)
        while abs(off := to - (before := self.board.pulse(output))) > off_by:
            self.press(off, begun)
            # A slow computer may take a moment, and another tap would come on top of this one.
            late = time.monotonic() + 2
            while self.board.pulse(output) == before and time.monotonic() < late:
                time.sleep(0.01)
            self.wait(output)

    def press(self, off: float, begun: float) -> None:
        assert self.terminal.program.poll() is None, self.terminal.shown
        assert time.monotonic() < begun + 60, self.terminal.shown
        self.terminal.type(RIGHT if off > 0 else LEFT)

    def wait(self, output: int) -> None:
        """Until the servo stands still."""
        before, since = -1, time.monotonic()
        while time.monotonic() < since + 0.2:
            if before != (before := self.board.pulse(output)):
                since = time.monotonic()
            time.sleep(0.02)

    def joint(self, name: str, degrees: float, off_by: float = 4) -> None:
        channel, zero, per_deg = MOUNTED[name]
        self.turn(channel, zero + per_deg * degrees, off_by)
        self.terminal.type("\n")

    def measure(self, name: str, angle: int = 90) -> None:
        self.steers(f"The {name}. Turn it until")
        self.joint(name, 0)
        self.answer("Which one?", {90: "1", 45: "2", -90: "3"}[angle])
        self.steers(f"Turn the {name} by")
        self.joint(name, angle)
        for way, end in zip(("one way", "the other way"), ENDS[name], strict=True):
            self.steers(f"turn it {way} as far as")
            self.joint(name, end, 15)
        self.terminal.until("It turns back by itself now.")


@pytest.fixture
def new_arm(monkeypatch: pytest.MonkeyPatch) -> Iterator[tuple[str, FakeBoard]]:
    monkeypatch.setattr(link, "PATIENCE", 0.2)
    board = FakeBoard(SlowClock())

    def answer(data: bytes) -> bytes:
        board.hear(data)
        return board.say()

    with at_a_port(answer) as port:
        yield port, board


def test_the_wizard_knows_the_same_pins_as_the_board() -> None:
    works = []
    for pin in range(49):
        output = Output(channel=False, number=pin, shortest=1000, longest=2000, fastest=1000)
        if FakeBoard().ask(Kind.CONFIGURE, configure([output])).kind != ERROR:
            works.append(pin)
    assert tuple(works) == homemade.PINS


@pytest.mark.keeps_time
def test_an_arm_that_nobody_has_measured(
    home: Path, new_arm: tuple[str, FakeBoard], start: Callable[..., Terminal]
) -> None:
    port, board = new_arm
    terminal = start("setup", "--port", port, first=FAST)
    person = Person(board, terminal)
    person.answer("Which one?", "2")
    person.answer("Press Enter once all of that is done.")
    person.answer("What do you want to call the arm?", "Tin Man")
    person.answer("How many?", "5")
    for letter, length in SIZES.items():
        person.answer(f"{letter}, from" if len(letter) == 1 else letter, str(length))
    person.answer("Which one?", "pins")
    person.answer("6 numbers:", "13 14 12 25 26 27")
    terminal.until("only these pins work")
    person.answer("6 numbers:", "13 14 25 26 27 32")
    switch_on(person)

    for moved in ("base", "elbow", "shoulder", "wrist", "hand", "gripper"):
        person.answer("Watch, and press Enter.")
        person.answer("What moved?", moved, 60)
    person.measure("shoulder", 45)
    person.steers("The elbow. Turn it until")
    terminal.type(" ")
    assert terminal.ends() == 130, terminal.shown
    assert "You stopped it." in terminal.shown
    assert "What you have measured is kept" in terminal.shown
    assert all(board.pulse(i) for i in range(6))  # it holds itself, as the last words say
    assert own.config() is None
    assert own.calibration() is None

    kept = yaml.safe_load((home / "setup.yaml").read_text())
    assert kept["measured places"] == "0 2 1 3 4 5"
    zero, per_deg, low, high = map(float, kept["measured shoulder"].split())
    assert (zero, per_deg) == pytest.approx(MOUNTED["shoulder"][1:], abs=5)
    assert (low, high) == pytest.approx(ENDS["shoulder"], abs=ROUGHLY)


def keep(home: Path, *measured: str) -> None:
    """What the wizard remembers of someone who has measured these."""
    actuators = [{"type": "pwm_servo", "channel": i} for i in range(6)]
    kept = {"name": "tin-man", "joints": "5", "wiring": "board", "channels": "0 1 2 3 4 5"}
    kept |= {"about": f"tin-man: {actuators}", "measured places": "0 2 1 3 4 5"}
    kept |= dict(zip(homemade.LENGTHS, map(str, SIZES.values()), strict=True))
    numbers: dict[str, tuple[float, ...]] = {"gripper": (CLOSED, OPEN)}
    numbers |= {name: (zero, scale, *ENDS[name]) for name, (_, zero, scale) in MOUNTED.items()}
    kept |= {f"measured {name}": " ".join(map(str, numbers[name])) for name in measured}
    (home / "setup.yaml").write_text(yaml.safe_dump(kept))


@pytest.mark.keeps_time
@pytest.mark.parametrize("places", ["0 1 2 3 4 5", "0 2 1 3 4 5"])
def test_an_arm_that_someone_else_has_described(
    home: Path, new_arm: tuple[str, FakeBoard], start: Callable[..., Terminal], places: str
) -> None:
    """Its lengths are known, and it has its plugs where its profile says, or else not."""
    port, board = new_arm
    channels = [*(MOUNTED[name][0] for name in JOINTS), 5]
    servos = [{"type": "pwm_servo", "channel": channel} for channel in channels]
    robot = template.draw(
        library.own_arms() / "their-arm",
        Measured("their-arm", "Their arm", Sizes(*SIZES.values()), servos, ENDS, (90, 0)),
    )
    profile = robot.profile
    actuators = [*(joint.actuator for joint in profile.joints), profile.gripper.actuator]
    keep(home, *JOINTS, "gripper")
    kept = yaml.safe_load((home / "setup.yaml").read_text())
    dumped = [servo.model_dump(exclude_none=True) for servo in actuators if servo]
    kept |= {"about": f"their-arm: {dumped}", "measured places": places}
    (home / "setup.yaml").write_text(yaml.safe_dump(kept))

    terminal = start("setup", "--arm", "their-arm", "--port", port, first=FAST)
    person = Person(board, terminal)
    person.answer("Press Enter once all of that is done.")
    terminal.until("shoulder  channel 2")
    person.answer("Press Enter if yours are the same.")
    switch_on(person)
    person.answer("Are all plugs still the same?", "yes", 60)
    if places != "0 1 2 3 4 5":
        assert terminal.ends() == 4, terminal.shown
        assert "some plugs are in the wrong places" in terminal.shown
        return
    say_yes(person, "shoulder", "elbow", "wrist", "base", "hand", "gripper")
    person.answer("Clear the space in front of it")
    terminal.until("This is its home pose.", 60)
    # The board's outputs are in the order of the profile now, wherever they are plugged in.
    for i, there in enumerate(np.degrees(robot.home)):
        _, zero, per_deg = MOUNTED[JOINTS[i]]
        assert board.pulse(i) == pytest.approx(zero + per_deg * there, abs=2)
    person.answer("Press Enter.")
    terminal.until("Which paper is it?")
    assert not any(board.pulse(i) for i in range(6))


def switch_on(person: Person) -> None:
    person.answer("Press Enter.")
    person.answer('Type "go"', "go")
    person.answer("pull that out from the side", "", 60)


def go_on(person: Person, *measured: str) -> None:
    person.answer("Press Enter once all of that is done.")
    for question in ("What do you want to call the arm?", "How many?", "A,", "B,", "C,", "D,"):
        person.answer(question)
    for question in ("wide", "far apart", "Which one?", "6 numbers:"):
        person.answer(question)
    switch_on(person)
    person.answer("Are all plugs still the same?", "yes")
    say_yes(person, *measured)


def say_yes(person: Person, *measured: str) -> None:
    for name in measured:
        if name == "base":
            person.answer("leans the arm forward by itself now", "", 60)
        person.answer(f"The {name} was measured the last time.", "yes", 60)


def test_another_arm_with_the_same_name() -> None:
    """The old one's zero points must never move the new one, and its runs don't count for it."""
    assert homemade._forget_the_old_one("tin-man") == 1
    servos = [{"type": "pwm_servo", "channel": i} for i in range(6)]
    arm = Measured("tin-man", "Tin Man", Sizes(*SIZES.values()), servos, ENDS, (90, 0))
    template.draw(library.own_arms() / "tin-man", arm)
    assert homemade._forget_the_old_one("tin-man") == 1  # it was never finished, and never ran
    old = own.Calibration(
        arm_model="tin-man",
        made=datetime.now(UTC),
        zeros=dict.fromkeys(ENDS, 1500),
        us_per_deg=dict.fromkeys(ENDS, 11.0),
        gripper_closed=1900,
        gripper_open=1200,
        ends_deg={name: (float(low), float(high)) for name, (low, high) in ENDS.items()},
    )
    own.save(old)
    assert homemade._forget_the_old_one("another-arm") == 1
    assert own.calibration() == old
    assert homemade._forget_the_old_one("tin-man") == 2
    assert own.calibration() is None


def test_an_arm_that_cannot_get_home(capsys: pytest.CaptureFixture[str]) -> None:
    servos = [{"type": "pwm_servo", "channel": i} for i in range(6)]
    arm = Measured("tin-man", "Tin Man", Sizes(*SIZES.values()), servos, ENDS, (90, 0))
    robot = template.draw(library.own_arms() / "tin-man", arm)
    mine = {name: homemade.Servo(1500, 11, ends) for name, ends in ENDS.items()}
    homemade._reaches_home(robot, mine)
    mine["wrist"] = homemade.Servo(1500, 11, (-30, 20))
    with pytest.raises(typer.Exit):
        homemade._reaches_home(robot, mine)
    assert "needs its wrist at" in capsys.readouterr().err


@pytest.mark.keeps_time
def test_going_on_where_someone_stopped(
    home: Path, new_arm: tuple[str, FakeBoard], start: Callable[..., Terminal]
) -> None:
    port, board = new_arm
    keep(home, "shoulder", "elbow", "wrist", "base")
    terminal = start("setup", "--arm", "homemade", "--port", port, first=FAST)
    person = Person(board, terminal)
    go_on(person, "shoulder", "elbow", "wrist", "base")
    person.measure("hand", 45)
    person.steers("Close it until the fingers just touch")
    person.turn(5, CLOSED)
    terminal.type("\n")
    person.steers("Open it as wide as it should go")
    person.turn(5, OPEN, 15)
    terminal.type("\n")
    terminal.until("Clear the space in front of it")
    terminal.type("\x03")
    assert terminal.ends() == 130, terminal.shown
    assert "What you have measured is kept" in terminal.shown
    kept = yaml.safe_load((home / "setup.yaml").read_text())
    assert kept["measured wrist"] == "1050.0 10.9 -30 121"
    zero, per_deg, low, high = map(float, kept["measured hand"].split())
    assert (zero, per_deg) == pytest.approx(MOUNTED["hand"][1:], abs=5)
    assert (low, high) == pytest.approx(ENDS["hand"], abs=ROUGHLY)
    closed, opened = map(float, kept["measured gripper"].split())
    assert (closed, opened) == pytest.approx((CLOSED, OPEN), abs=16)


@pytest.mark.keeps_time
@pytest.mark.rendering
def test_the_check_with_a_sheet_of_paper_and_then_a_skill(
    home: Path, new_arm: tuple[str, FakeBoard], start: Callable[..., Terminal]
) -> None:
    port, board = new_arm
    everything = ("shoulder", "elbow", "wrist", "base", "hand", "gripper")
    keep(home, *everything)
    terminal = start("setup", "--arm", "homemade", "--port", port, first=FAST)
    person = Person(board, terminal)
    go_on(person, *everything)
    person.answer("Clear the space in front of it")
    terminal.until("This is its home pose.", 60)
    person.answer("Press Enter.")
    person.answer("[A4/Letter]", "a4", 60)
    terminal.until("Fold it in half, because")
    assert not any(board.pulse(i) for i in range(6))  # or nobody could lay the sheet under it
    terminal.until("you have just seen it")
    person.answer('Type "go"', "go")
    person.answer("pull that out from the side", "", 60)
    robot = library.arm("tin-man")
    kinematics, joints = Kinematics(robot), robot.home
    for corner, (deep, side) in A4.items():
        person.steers(f"Bring the closed fingertips to the {corner} corner")
        place = Pose(
            position=(0.13 + 0.297 / 2 * deep, 0.21 / 2 * side, 0),  # it is folded
            rotation=frames.pointing_down(math.pi / 2),
        )
        joints = kinematics.reach(place, joints, tilt=math.radians(70), turn=math.pi)
        for i, name in enumerate(JOINTS):
            _, zero, per_deg = MOUNTED[name]
            terminal.type(str(i + 1))
            person.turn(i, zero + per_deg * math.degrees(joints[i]))
        terminal.type("\n")
    person.steers("Bring the arm to one side of the sheet")
    terminal.type("\n")
    person.answer("Press Enter.")
    assert terminal.ends() == 0, terminal.shown
    assert not any(board.pulse(i) for i in range(6))  # it is limp

    assert own.config() == own.Config(arm="tin-man", port=port)
    saved = own.calibration()
    assert saved
    for name, (_, zero, per_deg) in MOUNTED.items():
        assert saved.us_per_deg[name] == pytest.approx(per_deg, abs=0.2)
        assert saved.zeros[name] == pytest.approx(zero, abs=15)
        assert np.allclose(saved.ends_deg[name], ENDS[name], atol=2)
    channels = [joint.actuator.channel for joint in robot.profile.joints]  # type: ignore[union-attr]
    assert channels == [0, 2, 1, 3, 4]

    # Nobody has written a line about this arm, and a skill that knows nothing about it works.
    ran = start("run", "pick-cube", "--object", "red cube", "--sim", "--headless")
    assert ran.ends(60) == 0, ran.shown
    assert "It worked" in ran.shown
