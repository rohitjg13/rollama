"""Runs on a real arm: a program in its own terminal, and a fake SO-101 on a serial port."""

import contextlib
import json
import os
import re
import signal
import socket
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path

import numpy as np
import pytest

from conftest import set_up
from ropaca import recorder
from ropaca.runtime import remote
from servos import TARGET, TORQUE, Servo, ServoArm, steps

# What the installed command does, with three differences:
# - It takes over the terminal, so that Ctrl+C reaches it there.
# - macOS refuses the usual speed for a port that isn't real.
# - A busy computer may be late. How late is too late has tests of its own.
PROGRAM = """
import fcntl, sys, termios
if sys.stdin.isatty():
    fcntl.ioctl(0, termios.TIOCSCTTY, 0)
from ropaca.serial_bus import bus
bus.BAUD, bus.PATIENCE = 115200, 0.2
from ropaca.runtime import controller
controller.LATEST, controller.PATIENCE = 2, 10
from ropaca.cli import main
main()
"""


@pytest.fixture(autouse=True)
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("ROPACA_HOME", str(tmp_path))
    monkeypatch.delenv("ROPACA_ARM", raising=False)
    monkeypatch.setenv("NO_COLOR", "1")
    return tmp_path


class Terminal:
    """A program in a terminal of its own."""

    def __init__(self, *words: str) -> None:
        import pty

        self.ours, theirs = pty.openpty()
        self.program = subprocess.Popen(
            [sys.executable, "-c", PROGRAM, *words],
            stdin=theirs,
            stdout=theirs,
            stderr=theirs,
            start_new_session=True,
        )
        os.close(theirs)
        self.shown = ""

    def until(self, text: str, seconds: float = 30) -> None:
        end = time.monotonic() + seconds
        while text not in self.shown:
            assert time.monotonic() < end, self.shown
            self._read()

    def type(self, keys: str) -> None:
        os.write(self.ours, keys.encode())

    def ends(self, seconds: float = 30) -> int:
        end = time.monotonic() + seconds
        while self.program.poll() is None:
            assert time.monotonic() < end, self.shown
            self._read()
        self._read()
        return self.program.returncode

    def close(self) -> None:
        with contextlib.suppress(OSError):
            os.close(self.ours)

    def _read(self) -> None:
        import select

        with contextlib.suppress(OSError):
            while select.select([self.ours], [], [], 0.05)[0]:
                said = os.read(self.ours, 10_000)
                if not said:  # the program has ended
                    return
                self.shown += said.decode().replace("\r\n", "\n")


@pytest.fixture
def arm(plugged_in: tuple[str, ServoArm]) -> ServoArm:
    set_up(*plugged_in)
    return plugged_in[1]


@pytest.fixture
def start() -> Iterator[Callable[..., Terminal]]:
    started: list[Terminal] = []

    def start(*words: str) -> Terminal:
        started.append(Terminal(*words))
        return started[-1]

    yield start
    for each in started:
        each.program.kill()
        each.program.wait()
        each.close()


def servos(arm: ServoArm) -> list[Servo]:
    return list(arm.servos.servos.values())


def places(arm: ServoArm) -> list[float]:
    arm.servos.pass_time()
    return [servo.place for servo in servos(arm)]


def moves(arm: ServoArm, seconds: float = 0.5) -> bool:
    before = places(arm)
    time.sleep(seconds)
    return places(arm) != pytest.approx(before, abs=15)


def comes_to_rest(arm: ServoArm) -> bool:
    """Soon, and for good. How soon exactly, a busy computer can't tell."""
    return any(not moves(arm) for _ in range(4)) and not moves(arm, 1)


def test_a_run_from_beginning_to_end(
    arm: ServoArm, start: Callable[..., Terminal], capsys: pytest.CaptureFixture[str]
) -> None:
    arm.servos[1].place += steps(np.radians(20))  # someone left it turned to the side
    program = start("run", "wave", "--times", "1", "--speed", "1")
    program.until('Type "go"')
    assert "Nobody has tested it on a real SO-101." in program.shown
    assert "This one is real." in program.shown
    assert "at most 25% of what the arm may do, because this version of the skill" in program.shown
    assert not any(servo[TORQUE, 1] for servo in servos(arm))
    program.type("go\n")
    assert program.ends(60) == 0, program.shown
    assert "It worked." in program.shown
    assert "`ropaca stop --release` lets go of it" in program.shown
    assert "In simulation" not in program.shown

    # It holds its home pose.
    assert all(servo[TORQUE, 1] == 1 for servo in servos(arm))
    assert comes_to_rest(arm)
    home = ServoArm.of(arm.robot).servos
    for number in range(1, 6):
        assert arm.servos[number].place == pytest.approx(home[number].place, abs=15)

    run = recorder.load(1)
    assert not run.simulated
    assert run.speed == 0.25
    assert run.calibration
    assert run.events[0].time < 5
    assert any(event.text == "Went home, to begin from there." for event in run.events)
    listed = subprocess.run(
        [sys.executable, "-c", PROGRAM, "logs", "1"], capture_output=True, text=True
    ).stdout
    assert "wave 0.1.0 on a real SO-101" in listed

    # Now that it has run to its end once, it may go faster.
    again = start("run", "wave")
    again.until("at most 100% of what the arm may do\n")
    again.type("no\n")
    assert again.ends() == 130
    assert "Nothing has moved." in again.shown

    # The recorded movement can be looked at in simulation.
    replay = subprocess.run(
        [sys.executable, "-c", PROGRAM, "replay", "1", "--headless"], capture_output=True, text=True
    )
    assert replay.returncode == 0, replay.stdout + replay.stderr


def test_nobody_but_a_person_at_a_terminal_can_start_it(arm: ServoArm) -> None:
    for words in (("run", "wave"), ("run", "wave", "--json"), ("run", "wave", "--quiet")):
        done = subprocess.run(
            [sys.executable, "-c", PROGRAM, *words], input="go\n", capture_output=True, text=True
        )
        assert done.returncode == 5, done.stdout
        assert "a person has to agree to that" in done.stderr
    assert not any(servo[TORQUE, 1] or servo[TARGET, 2] for servo in servos(arm))


def test_what_was_typed_before_the_question_does_not_answer_it(
    arm: ServoArm, start: Callable[..., Terminal]
) -> None:
    program = start("run", "wave")
    program.type("go\ngo\ngo\n")
    program.until('Type "go"')
    time.sleep(0.5)
    assert program.program.poll() is None
    assert not any(servo[TORQUE, 1] for servo in servos(arm))


def begin(start: Callable[..., Terminal]) -> Terminal:
    program = start("run", "wave", "--times", "10")
    program.until('Type "go"')
    program.type("go\n")
    program.until("Went home, to begin from there.")
    time.sleep(1)
    return program


@pytest.mark.parametrize(
    "stop",
    [
        lambda program: program.type(" "),
        lambda program: program.type("\x03"),  # Ctrl+C
        lambda program: program.type("\x1a"),  # Ctrl+Z
        lambda program: program.close(),
        lambda program: program.program.send_signal(signal.SIGTERM),
    ],
    ids=["space bar", "Ctrl+C", "Ctrl+Z", "closed terminal", "kill"],
)
def test_ways_to_stop_it(
    arm: ServoArm, start: Callable[..., Terminal], stop: Callable[[Terminal], None]
) -> None:
    program = begin(start)
    assert moves(arm)
    stop(program)
    assert comes_to_rest(arm)
    assert all(servo[TORQUE, 1] == 1 for servo in servos(arm))
    assert program.ends() in (130, 120)  # 120: Python could not print to a closed terminal
    result = recorder.load(1).result
    assert result
    assert result.code == "stopped_by_user"


@pytest.mark.parametrize("release", [False, True])
def test_stopping_it_from_another_terminal(
    arm: ServoArm, start: Callable[..., Terminal], release: bool
) -> None:
    program = begin(start)
    words = ["stop", "--release", "--yes"] if release else ["stop"]
    done = subprocess.run(
        [sys.executable, "-c", PROGRAM, *words], capture_output=True, text=True, stdin=-3
    )
    assert done.returncode == 0, done.stderr
    assert "Stopped wave. " + ("The arm has let go" if release else "The arm stands") in done.stdout
    assert all(servo[TORQUE, 1] == (0 if release else 1) for servo in servos(arm))
    assert comes_to_rest(arm)
    assert program.ends() == 130


def test_a_program_that_is_killed(
    arm: ServoArm, start: Callable[..., Terminal], home: Path
) -> None:
    program = begin(start)
    program.program.kill()
    program.program.wait()
    assert (home / "running.json").exists()
    assert comes_to_rest(arm)  # the servos hold the last place that they were told
    told = subprocess.run(
        [sys.executable, "-c", PROGRAM, "stop"], capture_output=True, text=True
    ).stdout
    assert "Nothing that ropaca started is moving an arm" in told
    freed = subprocess.run(
        [sys.executable, "-c", PROGRAM, "stop", "--release", "--yes"],
        capture_output=True,
        text=True,
        stdin=-3,
    )
    assert freed.returncode == 0, freed.stderr
    assert not any(servo[TORQUE, 1] for servo in servos(arm))


def test_a_cable_that_is_pulled_out(arm: ServoArm, start: Callable[..., Terminal]) -> None:
    program = begin(start)
    arm.servos.silent.update((4, 5, 6))
    assert program.ends() == 4
    assert "doesn't react to a stop. Switch off its power now" in program.shown
    assert re.search(r"The wrist flex servo \(ID 4\)", program.shown)


def test_two_programs_cannot_have_the_arm(arm: ServoArm, start: Callable[..., Terminal]) -> None:
    begin(start)
    second = start("run", "wave")
    second.until('Type "go"')
    second.type("go\n")
    assert second.ends() == 4
    assert "Another program is using the arm" in second.shown


def test_an_arm_that_lies_on_the_table(arm: ServoArm, start: Callable[..., Terminal]) -> None:
    for number, angle in ((2, 95), (3, -60), (4, 0)):
        joint = arm.robot.profile.joints[number - 1]
        zero = arm.encoders.zeros[number - 1]
        arm.servos[number].place = zero + steps(np.clip(np.radians(angle), *joint.limits))
    program = start("run", "wave")
    program.until('Type "go"')
    program.type("go\n")
    assert program.ends() == 5, program.shown
    assert "The arm can't start here, because" in program.shown
    assert "Move it by hand, close to its home pose" in program.shown
    assert not any(servo[TORQUE, 1] for servo in servos(arm))


def test_moving_it_with_the_keyboard(arm: ServoArm, start: Callable[..., Terminal]) -> None:
    def hold(key: str, seconds: float = 1) -> list[float]:
        before = places(arm)
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            program.type(key)
            time.sleep(0.03)
        assert comes_to_rest(arm)
        return [after - was for after, was in zip(places(arm), before, strict=True)]

    program = start("control")
    program.until('Type "go"')
    assert "This one is real." in program.shown
    assert not any(servo[TORQUE, 1] for servo in servos(arm))
    program.type("go\n")
    program.until("% open")
    turned = hold("\x1b[C")
    assert abs(turned[0]) > 100
    assert turned[1:] == pytest.approx([0] * 5, abs=15)
    program.type("5")
    turned = hold("\x1b[D")
    assert abs(turned[4]) > 100
    assert turned[:4] == pytest.approx([0] * 4, abs=15)
    assert abs(hold("\x1b[A")[5]) > 100
    program.type("h")
    program.until("It is home.")
    home = ServoArm.of(arm.robot).servos
    assert places(arm)[:5] == pytest.approx([home[i].place for i in range(1, 6)], abs=15)
    program.type("q")
    assert program.ends() == 0, program.shown
    assert "`ropaca stop --release` lets go of it" in program.shown
    assert all(servo[TORQUE, 1] == 1 for servo in servos(arm))


def test_the_space_bar_ends_the_keyboard_too(arm: ServoArm, start: Callable[..., Terminal]) -> None:
    program = start("control")
    program.until('Type "go"')
    program.type("go\n")
    program.until("% open")
    program.type("h")
    program.type(" ")
    assert program.ends() == 130, program.shown
    assert "You stopped it." in program.shown
    assert comes_to_rest(arm)


def test_moving_a_simulated_arm(start: Callable[..., Terminal]) -> None:
    program = start("control", "--headless")
    program.until("% open")
    assert "simulated. Choose a joint" in program.shown
    before = program.shown
    for _ in range(20):
        program.type("\x1b[C")
        time.sleep(0.03)
    program.type("q")
    assert program.ends() == 0, program.shown
    assert "stop --release" not in program.shown
    assert len(set(re.findall(r"shoulder pan +(-?\d+)°", program.shown[len(before) - 80 :]))) > 3


# --- The socket behind `ropaca stop` ----------------------------------------------------------


def test_only_the_same_user_can_stop_it(home: Path) -> None:
    orders: list[str] = []

    def obey(order: remote.Order) -> bool:
        orders.append(order)
        return True

    with remote.reachable("a test", obey):
        file = home / "running.json"
        assert file.stat().st_mode & 0o077 == 0
        port = json.loads(file.read_text())["port"]
        silent = socket.create_connection(("127.0.0.1", port))  # says nothing, and holds up nobody
        for said in (b"stop\n", b"0000 stop\n", b"GET / HTTP/1.1\r\n\r\n", b"\xff\xfe\n"):
            with socket.create_connection(("127.0.0.1", port), 1) as stranger:
                stranger.sendall(said)
                assert stranger.makefile("rb").read() == b""
        assert orders == []
        assert remote.order("release") == "a test"
        assert orders == ["release"]
        silent.close()
    assert remote.order("stop") is None


def test_an_arm_that_does_not_confirm_the_stop() -> None:
    with (
        remote.reachable("a test", lambda order: False),
        pytest.raises(remote.NoReaction),
    ):
        remote.order("stop")


def test_a_program_that_hangs(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(remote, "PATIENCE", 0.2)
    free = threading.Event()
    with remote.reachable("a test", lambda order: free.wait(5)):
        with pytest.raises(remote.NoReaction):
            remote.order("stop")
        free.set()
