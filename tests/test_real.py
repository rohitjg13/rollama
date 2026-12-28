"""Runs on a real arm: a program in its own terminal, and a fake SO-101 on a serial port."""

import json
import re
import signal
import socket
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from typer.testing import CliRunner

from conftest import changed_skill, others_can_read
from ropaca import library, own, recorder
from ropaca.cli import app, real
from ropaca.protocol import Result
from ropaca.runtime import remote
from servos import STATUS, TARGET, TORQUE, ServoArm, comes_to_rest, moves, servos, steps
from terminal import PROGRAM, Terminal

pytestmark = pytest.mark.usefixtures("home")


def test_a_run_from_beginning_to_end(
    arm: ServoArm, start: Callable[..., Terminal], capsys: pytest.CaptureFixture[str]
) -> None:
    arm.servos[1].place += steps(np.radians(20))  # someone left it turned to the side
    program = start("run", "wave", "--times", "1", "--speed", "1")
    program.until('Type "go"')
    assert "Nobody has tested it on a real SO-101." in program.shown
    assert "This one is real." in program.shown
    assert "at most 25% of what the arm may do, until this version of the skill" in program.shown
    assert not any(servo[TORQUE, 1] for servo in servos(arm))
    program.type("go\n")
    program.until("The arm holds itself now. Let go of it, and step back.")
    assert not moves(arm)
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

    # Now that it has worked once, it may go faster.
    again = start("run", "wave")
    again.until("at most 100% of what the arm may do. That is up to four times as fast as the last")
    again.until("Nobody has tested it on a real SO-101. You have run it here, and it worked 1 of 1")
    again.until('Type "go"')
    again.type("no\n")
    assert again.ends() == 130
    assert "Nothing has moved." in again.shown

    # The recorded movement can be looked at in simulation.
    replay = subprocess.run(
        [sys.executable, "-c", PROGRAM, "replay", "1", "--headless"], capture_output=True, text=True
    )
    assert replay.returncode == 0, replay.stdout + replay.stderr


def ran(**changes: object) -> recorder.Run:
    """What is left of a trial of `wave` that worked on this arm."""
    folder, skill = library.skill("wave")
    robot = library.arm("so101")
    config = own.config()
    assert config
    run = recorder.Run(
        started=datetime.now(UTC),
        ropaca="0.3.0",
        skill="wave",
        skill_version=skill.version,
        skill_hash=library.fingerprint(folder),
        arm="so101",
        arm_name="SO-101",
        arm_model="so101",
        profile_version=robot.profile.profile_version,
        simulated=False,
        seed=0,
        speed=1,
        params={},
        test=datetime(2026, 12, 27, tzinfo=UTC),
        calibration=real.mine(robot, config).calibration,
    ).model_copy(update=changes)
    return recorder.Recording(run, robot.joints).finish(Result(success=True), 1, "", (), "")


def test_nobody_but_a_person_at_a_terminal_can_start_it(arm: ServoArm) -> None:
    for words in (("run", "wave"), ("run", "wave", "--json"), ("run", "wave", "--quiet")):
        done = subprocess.run(
            [sys.executable, "-c", PROGRAM, *words], input="go\n", capture_output=True, text=True
        )
        assert done.returncode == 5, done.stdout
        assert "a person has to agree to that" in done.stderr
        for _ in range(20):  # not even once it is verified
            ran()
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


def test_only_a_success_on_this_very_arm_allows_full_speed(arm: ServoArm) -> None:
    folder, skill = library.skill("wave")
    robot, config = library.arm("so101"), own.config()
    assert config
    mine = real.mine(robot, config)
    assert real.speed_for(skill, folder, mine) == 0.25
    for changes in (
        {"calibration": "another"},
        {"skill_hash": "another"},
        {"profile_version": "99.0.0"},
        {"simulated": True},
    ):
        ran(**changes)
    recorder.judge(ran().id, False)
    recorder.leave_out(ran().id, "I helped it.")
    assert real.speed_for(skill, folder, mine) == 0.25
    ran()
    assert real.speed_for(skill, folder, mine) == 1


def test_tests_count_only_for_the_files_that_were_tested(arm: ServoArm, tmp_path: Path) -> None:
    """A folder from elsewhere can have the name and the version of one that is known to work."""
    for _ in range(20):
        ran()
    assert "wave on SO-101: VERIFIED" in CliRunner().invoke(app, ["check", "wave"]).output
    other = changed_skill(tmp_path / "x", "wave", ("def wave(", "\ndef wave("), file="skill.py")
    shown = CliRunner().invoke(app, ["check", other]).output
    assert "wave on SO-101: UNTESTED" in shown
    assert "Nobody has tested it on a real SO-101." in shown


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
    assert "Stopped wave. The arm " + ("is limp" if release else "stands still") in done.stdout
    assert all(servo[TORQUE, 1] == (0 if release else 1) for servo in servos(arm))
    assert comes_to_rest(arm)
    assert program.ends() == 130


def test_letting_go_stops_the_arm_before_it_asks(
    arm: ServoArm, start: Callable[..., Terminal]
) -> None:
    program = begin(start)
    other = start("stop", "--release")
    other.until("Press Enter to let go of it.")
    assert comes_to_rest(arm)
    assert all(servo[TORQUE, 1] == 1 for servo in servos(arm))
    assert program.ends() == 130
    other.type("\n")
    assert other.ends() == 0, other.shown
    assert "The arm is limp now. Lower it to the table." in other.shown
    assert not any(servo[TORQUE, 1] for servo in servos(arm))


def test_letting_go_works_when_something_is_wrong(arm: ServoArm) -> None:
    def let_go() -> "subprocess.CompletedProcess[str]":
        for servo in servos(arm):
            servo.write(TORQUE, b"\x01")
        return subprocess.run(
            [sys.executable, "-c", PROGRAM, "stop", "--release", "--yes"],
            capture_output=True,
            text=True,
            stdin=subprocess.DEVNULL,
        )

    arm.servos[2][STATUS, 1] = 0b100100  # too hot, and it has to work too hard
    arm.servos[4].limit(0, 4095)  # and this one is new
    assert let_go().returncode == 0
    assert not any(servo[TORQUE, 1] for servo in servos(arm))
    arm.servos.silent.add(3)
    done = let_go()
    assert done.returncode == 4
    assert "The elbow flex doesn't answer" in done.stderr
    assert "switch off its power" in done.stderr
    assert [servo[TORQUE, 1] for servo in servos(arm)] == [0, 0, 1, 0, 0, 0]


def test_a_stop_right_after_the_start_counts(arm: ServoArm, start: Callable[..., Terminal]) -> None:
    program = start("run", "wave")
    program.until('Type "go"')
    program.type("go\n")
    while remote.order("stop") is None:  # before there is anything to see
        time.sleep(0.001)
    assert program.ends() == 130, program.shown
    assert "Went home" not in program.shown
    assert not moves(arm)


def test_a_simulated_arm_does_not_hide_the_real_one(
    arm: ServoArm, start: Callable[..., Terminal]
) -> None:
    program = begin(start)
    simulated = start("control", "--sim", "--headless")
    simulated.until("% open")
    assert remote.order("stop") == "wave"
    assert comes_to_rest(arm)
    assert program.ends() == 130
    simulated.type("q")
    assert simulated.ends() == 0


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


def test_a_gripper_that_someone_opened_wide(arm: ServoArm, start: Callable[..., Terminal]) -> None:
    arm.servos[6].place = arm.encoders.closed - 2000  # it can go further than ropaca lets it
    program = start("run", "wave")
    program.until('Type "go"')
    program.type("go\n")
    assert program.ends() == 5, program.shown
    assert "because the gripper is open further than it may be" in program.shown
    assert program.shown.count("The arm can't start here") == 1
    assert not any(servo[TORQUE, 1] for servo in servos(arm))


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


# --- The socket behind `ropaca stop` ----------------------------------------------------------


def test_a_stop_while_it_starts_to_listen(home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """At every moment there is either nobody to stop, or somebody who hears it."""
    heard = []
    write = json.dump

    def dump(*args: Any) -> None:
        heard.append(remote.order("stop"))  # the file is open by now, and nothing is in it yet
        write(*args)
        heard.append(remote.order("stop"))

    monkeypatch.setattr(json, "dump", dump)
    with remote.reachable("a test", lambda order: True):
        assert heard == [None, None]
        assert remote.order("stop") == "a test"


def test_only_the_same_user_can_stop_it(home: Path, capfd: pytest.CaptureFixture[str]) -> None:
    orders: list[str] = []

    def obey(order: remote.Order) -> bool:
        orders.append(order)
        return True

    with remote.reachable("a test", obey):
        file = home / "running.json"
        assert not others_can_read(file)
        port = json.loads(file.read_text())["port"]
        silent = socket.create_connection(("127.0.0.1", port))  # says nothing, and holds up nobody
        strange = b"GET / HTTP/1.1\r\n\r\n", b"\xff\xfe\n", b"\xff stop\n"
        for said in (b"stop\n", b"0000 stop\n", *strange):
            with socket.create_connection(("127.0.0.1", port), 1) as stranger:
                stranger.sendall(said)
                assert stranger.makefile("rb").read() == b""
        assert orders == []
        assert remote.order("release") == "a test"
        assert orders == ["release"]
        silent.close()
    assert remote.order("stop") is None
    assert capfd.readouterr() == ("", "")  # whoever watches the arm reads this terminal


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
