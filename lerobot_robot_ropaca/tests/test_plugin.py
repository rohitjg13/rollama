"""The plugin in the real LeRobot. From ropaca's folder, in an environment that has both:

PYTHONPATH=tests python -m pytest -p conftest lerobot_robot_ropaca
"""

import math
import os
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from lerobot.robots import make_robot_from_config
from lerobot.teleoperators import make_teleoperator_from_config
from lerobot.utils import keyboard_input

from lerobot_robot_ropaca import Ropaca, RopacaConfig, RopacaKeysConfig
from ropaca import library
from ropaca.cli import real
from ropaca.cli.steering import RIGHT, UP
from ropaca.runtime import controller, remote, run
from ropaca.types import TICK
from servos import TORQUE, ServoArm, comes_to_rest, moves, places, servos
from terminal import Terminal

pytestmark = pytest.mark.usefixtures("home")

HOME = [*np.degrees(library.arm("so101").home), 0.0]

# So that `Terminal` starts LeRobot's program instead of ropaca's own.
TELEOPERATE = """
import ropaca.cli
from lerobot.scripts.lerobot_teleoperate import main
ropaca.cli.main = main
"""
WAVES = ("--robot.type=ropaca", "--teleop.type=waves", "--fps=30")


@pytest.fixture
def waves(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """LeRobot only finds what looks installed."""
    folder = tmp_path / "lerobot_teleoperator_waves-0.dist-info"
    folder.mkdir()
    (folder / "METADATA").write_text(
        "Metadata-Version: 2.1\nName: lerobot_teleoperator_waves\nVersion: 0\n"
    )
    paths = (str(tmp_path), str(Path(__file__).parent), os.environ.get("PYTHONPATH", ""))
    monkeypatch.setenv("PYTHONPATH", os.pathsep.join(paths))


@pytest.fixture
def simulated() -> Iterator[Callable[..., Ropaca]]:
    made: list[Ropaca] = []

    def make(**options: Any) -> Ropaca:
        config = RopacaConfig(arm="so101", sim=True, **{"pictures": False, **options})
        made.append(make_robot_from_config(config))
        made[-1].connect()
        return made[-1]

    yield make
    for each in made:
        each.disconnect()


def action(robot: Ropaca, *numbers: float) -> dict[str, float]:
    return dict(zip(robot.action_features, numbers, strict=True))


def seen(robot: Ropaca) -> list[float]:
    return [robot.get_observation()[name] for name in robot.action_features]


@pytest.mark.parametrize("pictures", ["false", pytest.param("true", marks=pytest.mark.rendering)])
def test_lerobots_own_program_moves_a_simulated_arm(waves: None, pictures: str) -> None:
    done = subprocess.run(
        [
            *(sys.executable, "-m", "lerobot.scripts.lerobot_teleoperate", *WAVES),
            *("--robot.sim=true", f"--robot.pictures={pictures}", "--teleop_time_s=2"),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    assert "Teleop loop time" in done.stdout


def test_its_names_units_and_clock(simulated: Callable[..., Ropaca]) -> None:
    robot = simulated(speed=1.0)
    names = ["shoulder_pan", "shoulder_lift", "elbow_flex", "wrist_flex", "wrist_roll", "gripper"]
    assert list(robot.action_features) == [f"{name}.pos" for name in names]
    assert robot.robot_type == "ropaca_so101_simulated"
    assert seen(robot) == pytest.approx(HOME, abs=1)
    before = robot._controller.state.time
    for i in range(1, 31):
        robot.send_action(action(robot, HOME[0] + i, *HOME[1:5], i))
    assert robot._controller.state.time - before == pytest.approx(1)
    for _ in range(10):
        robot.send_action(action(robot, HOME[0] + 30, *HOME[1:5], 30))
    assert seen(robot) == pytest.approx([HOME[0] + 30, *HOME[1:5], 30], abs=1.5)


def test_a_far_jump_becomes_a_slow_movement(simulated: Callable[..., Ropaca]) -> None:
    robot = simulated()
    far = action(robot, *HOME[:4], 1e6, HOME[5])
    fastest = np.degrees(library.arm("so101").max_speed[4]) * 0.25 * TICK
    before = seen(robot)[4]
    for ticks in (2, 1, 2):  # as 30 actions a second fit into 50 ticks
        told = robot.send_action(far)["wrist_roll.pos"]
        assert 0 < told - before <= fastest * ticks * 1.001
        before = told
    assert robot._adapter.too_fast == 3
    for _ in range(300):
        told = robot.send_action(far)["wrist_roll.pos"]
    end = math.degrees(library.arm("so101").limits[4, 1])
    assert told == pytest.approx(end)  # and so it can turn back at once
    assert seen(robot)[4] == pytest.approx(end, abs=1)


def test_numbers_that_cannot_be_meant_for_it(simulated: Callable[..., Ropaca]) -> None:
    robot = simulated()
    with pytest.raises(ValueError, match="isn't a number"):
        robot.send_action(action(robot, math.inf, *HOME[1:]))
    with pytest.raises(ValueError, match=r"This arm takes shoulder_pan\.pos, "):
        robot.send_action({"shoulder_pan.pos": 0.0})
    assert seen(robot) == pytest.approx(HOME, abs=1)


def test_following_a_leader_arm_from_here(simulated: Callable[..., Ropaca]) -> None:
    robot = simulated(follow_from_here=True, speed=1.0)
    leader = [40.0, -30, 20, 10, 5, 0]
    assert list(robot.send_action(action(robot, *leader)).values()) == pytest.approx(HOME, abs=1)
    for _ in range(20):
        told = robot.send_action(action(robot, *np.add(leader, [10, 0, 0, 0, 0, 60])))
    assert told["shoulder_pan.pos"] == pytest.approx(HOME[0] + 10, abs=1)
    assert told["gripper.pos"] == pytest.approx(60)


@pytest.mark.rendering
def test_what_a_simulated_camera_sees(simulated: Callable[..., Ropaca]) -> None:
    robot = simulated(pictures=True)
    image = robot.get_observation()["front"]
    assert image.shape == robot.observation_features["front"] == (480, 640, 3)
    assert image.std() > 5
    small = simulated(pictures=True, shrink=2)
    assert small.observation_features["front"] == (240, 320, 3)
    means = image.reshape(240, 2, 320, 2, 3).mean((1, 3)).round()
    assert np.array_equal(small.get_observation()["front"], means)


def test_the_keyboard_moves_it_and_brings_it_home(simulated: Callable[..., Ropaca]) -> None:
    robot = simulated(fps=10)
    hand = make_teleoperator_from_config(RopacaKeysConfig())
    hand.connect()  # there is no terminal here, so these tests are the keyboard

    def hold(key: str, times: int) -> list[float]:
        for _ in range(times):
            hand._press(key)
            told = robot.send_action(hand.get_action())
        return list(told.values())

    assert hold("", 5) == pytest.approx(HOME, abs=1)
    turned = hold(RIGHT, 20)
    assert abs(turned[0] - HOME[0]) > 10
    assert turned[1:] == pytest.approx(HOME[1:], abs=1)
    assert hold("", 10) == pytest.approx(turned, abs=5)
    hand._press("2")
    hold(UP, 10)
    assert hold("", 1)[5] > 5
    hand._press("h")
    assert hold("", 60)[:5] == pytest.approx(HOME[:5], abs=0.5)

    # Down to the table, and up again at once: the last target doesn't run away meanwhile.
    hand._press("2")
    hold(RIGHT, 150)
    aim, sent = robot.targets()
    assert abs(aim.joints - sent.joints).max() < 0.6

    # LeRobot's own keys come from here too, and only one of the two listens to the terminal.
    listener, events = keyboard_input.init_keyboard_listener()
    assert listener is None
    hand._press("\n")
    assert events["exit_early"]
    hand._press("\x7f")
    assert events["rerecord_episode"]
    hand._press("q")
    assert events["stop_recording"]
    hand.disconnect()
    assert keyboard_input.create_key_listener.__module__ == keyboard_input.__name__


def test_an_arm_that_is_not_set_up() -> None:
    with pytest.raises(ValueError, match="isn't set up on this computer"):
        make_robot_from_config(RopacaConfig(arm="so101"))


def test_nobody_can_agree_without_a_terminal(
    arm: ServoArm, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr("builtins.input", lambda question: "go")
    robot = make_robot_from_config(RopacaConfig())
    with pytest.raises(SystemExit) as ended:
        robot.connect()
    assert ended.value.code == 5
    assert "a person has to agree to that" in capfd.readouterr().err
    assert not robot.is_connected
    assert not any(servo[TORQUE, 1] for servo in servos(arm))


def test_a_driver_that_hangs(arm: ServoArm, monkeypatch: pytest.MonkeyPatch) -> None:
    """LeRobot gets its answers from a copy, so nothing else would show it."""
    monkeypatch.setattr(real, "ask_to_begin", lambda: None)
    monkeypatch.setattr(run, "LETTING_GO", 0.1)
    monkeypatch.setattr(controller, "LATEST", 2)
    robot = make_robot_from_config(RopacaConfig())
    robot.connect()
    robot.send_action(robot.get_observation())
    hangs = threading.Event()
    monkeypatch.setattr(robot._controller._safety, "send", lambda targets: hangs.wait(30))
    time.sleep(1.5)
    for call in (robot.get_observation, robot.disconnect):
        with pytest.raises(controller.Hangs, match="Switch off its power now"):
            call()
    assert not robot.is_connected
    hangs.set()


@pytest.mark.parametrize("how", ["ropaca stop", "Ctrl+C"])
def test_a_real_arm_asks_first_and_can_be_stopped(
    arm: ServoArm, waves: None, start: Callable[..., Terminal], how: str
) -> None:
    program = start(*WAVES, first=TELEOPERATE)
    program.until('Type "go"', 60)
    assert "This one is real." in program.shown
    assert "at most 25%" in program.shown
    assert not any(servo[TORQUE, 1] for servo in servos(arm))
    before = places(arm)
    program.type("go\n")
    program.until("Teleop loop time")
    time.sleep(1)
    assert moves(arm)
    assert abs(np.subtract(places(arm), before)).max() > 20
    if how == "ropaca stop":
        assert remote.order("stop") == "LeRobot"
    else:
        program.type("\x03")
    assert program.ends() != 0
    assert comes_to_rest(arm)
    assert "You stopped it." in program.shown
    assert "`ropaca stop --release` lets go of it" in program.shown
    assert all(servo[TORQUE, 1] == 1 for servo in servos(arm))  # it holds itself
    assert remote.order("stop") is None


def test_the_keyboard_and_a_real_arm(arm: ServoArm, start: Callable[..., Terminal]) -> None:
    program = start(
        *("--robot.type=ropaca", "--teleop.type=ropaca_keys", "--fps=30"), first=TELEOPERATE
    )
    program.until('Type "go"', 60)
    before = places(arm)
    program.type("\x1b[C" * 5)  # keys don't move it before that, and don't agree to anything
    time.sleep(0.5)
    assert not any(servo[TORQUE, 1] for servo in servos(arm))
    program.type("\ngo\n")
    assert program.ends() == 130, program.shown  # an arrow isn't "go" either
    assert places(arm) == before

    program = start(
        *("--robot.type=ropaca", "--teleop.type=ropaca_keys", "--fps=30"), first=TELEOPERATE
    )
    program.until('Type "go"', 60)
    program.type("go\n")
    program.until("Tab          the next joint")
    for _ in range(40):
        program.type("\x1b[C")
        time.sleep(0.04)
    assert moves(arm)
    assert abs(np.subtract(places(arm), before)).max() > 20
    program.type(" ")
    assert program.ends() != 0
    assert "You stopped it." in program.shown
    assert comes_to_rest(arm)


def test_no_as_an_answer(arm: ServoArm, waves: None, start: Callable[..., Terminal]) -> None:
    program = start(*WAVES, first=TELEOPERATE)
    program.until('Type "go"', 60)
    program.type("no\n")
    assert program.ends() == 130, program.shown
    assert "Nothing has moved." in program.shown
    assert not any(servo[TORQUE, 1] for servo in servos(arm))
