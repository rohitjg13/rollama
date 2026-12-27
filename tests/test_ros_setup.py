"""`ropaca setup` for an arm in ROS, and what happens with it afterwards. ROS is played, but the
bridge's server and the connection to it are real."""

import runpy
import shutil
import threading
from collections.abc import Callable, Iterator
from pathlib import Path

import numpy as np
import pytest
from ropaca_ros import driving
from ropaca_ros.driving import Driving
from ropaca_ros.server import Server
from typer.testing import CliRunner

from ropaca import bridge, library, own, recorder
from ropaca.cli import app
from ropaca.robot import Robot
from ropaca.types import now
from rosarm import FakeRos
from servos import Clock
from terminal import Terminal

URDF: str = runpy.run_path(str(Path(__file__).parents[1] / "ros/try/arm.py"))["urdf"]("motors")


class RealClock(Clock):
    def __call__(self) -> float:
        return now()

    def sleep(self, seconds: float) -> None:
        threading.Event().wait(seconds)


@pytest.fixture
def ros(home: Path, sketch: Robot, monkeypatch: pytest.MonkeyPatch) -> Iterator[FakeRos]:
    monkeypatch.setattr(driving, "LATE", 5)  # this computer may be busy
    ros = FakeRos(sketch, RealClock(), urdf=URDF)
    with Server(lambda: Driving(ros), "jazzy", home) as server:
        threading.Thread(target=server.serve_forever, args=(0.02,), daemon=True).start()
        yield ros
        server.shutdown()


def answer(terminal: Terminal, *answers: tuple[str, str]) -> None:
    for question, said in answers:
        terminal.until(question)
        terminal.shown = ""
        terminal.type(f"{said}\n")


def set_up(start: Callable[..., Terminal], *corrections: tuple[str, str]) -> Terminal:
    """Someone agrees to all suggestions, apart from these."""
    said = {
        "Which one? [1/2/3]": "3",
        "Press Enter once all of that is done.": "",
        "Press Enter once it is there and stands still.": "",
        "What do you want to call the arm?": "Lab arm",
        "when the gripper is closed, in mm? [0]": "",
        "as wide open as it should go, in mm? [32]": "30",
        "between the fingertips then? [64]": "60",
        "arm's own base above the table? [0]": "-10",
        "How many grams may it carry": "100",
        "may a joint turn at most?": "120",
        "faster, in degrees a second": "",
        "points out of the gripper?": "",
        "do the fingers close?": "",
        "Where is the point, as x y z in mm? [0 70 0]": "",
        "Does it look and move like yours?": "yes",
    } | dict(corrections)
    terminal = start("setup")
    answer(terminal, *said.items())
    return terminal


def test_both_sides_mean_the_same_controllers() -> None:
    assert (bridge.TRAJECTORIES, bridge.GRIPPERS) == (driving.TRAJECTORIES, driving.GRIPPERS)


def test_an_arm_from_ros_waves(ros: FakeRos, start: Callable[..., Terminal]) -> None:
    terminal = set_up(start)
    assert terminal.ends() == 0, terminal.shown
    assert own.config() == own.Config(arm="lab-arm", port="ROS 2")
    robot = library.arm("lab-arm")
    assert robot.profile.controller.arm_controller == "arm"
    assert np.degrees(robot.home) == pytest.approx([0, 0, 0, 90, 0], abs=0.01)

    checked = CliRunner().invoke(app, ["doctor"])
    assert checked.exit_code == 0, checked.output
    assert "in ROS 2 Jazzy" in checked.output

    program = start("run", "wave", "--times", "1")
    program.until('Type "go"')
    assert "lab-arm on ROS 2. This one is real." in program.shown
    assert "Its motors are on already" in program.shown
    program.type("go\n")
    assert program.ends(60) == 0, program.shown
    assert "limp" not in program.shown
    run = recorder.load(1)
    assert run.result
    assert run.result.success
    assert not run.simulated
    assert np.ptp([told[:5] for told in ros.told], axis=0).max() > 0.2  # the arm in ROS did move

    released = CliRunner().invoke(app, ["stop", "--release", "--yes"])
    assert "can't make an arm in ROS limp" in " ".join(released.output.split())


def test_an_arm_that_ros_only_simulates_never_counts_as_real(
    ros: FakeRos, start: Callable[..., Terminal]
) -> None:
    ros.simulated = True
    assert set_up(start).ends() == 0
    ros.others_there = ["/move_group"]
    program = start("run", "wave", "--times", "1")
    program.until('Type "go"')
    assert "ROS only simulates it" in program.shown
    assert "This one is real" not in program.shown
    assert "can move this arm too: /move_group" in program.shown  # before anyone says go
    program.type("go\n")
    assert program.ends(60) == 0, program.shown
    assert recorder.load(1).simulated

    again = start("setup")
    again.until("Setting up an arm that runs in ROS 2")
    again.type("\x03")
    assert again.ends() != 0
    shutil.rmtree(library.own_arms() / "lab-arm")
    start("setup").until("Which arm do you have?")


def test_nobody_agrees_to_what_came_out(ros: FakeRos, start: Callable[..., Terminal]) -> None:
    terminal = set_up(start, ("Does it look and move like yours?", "no"))
    assert terminal.ends() == 4
    assert "won't move the real one" in terminal.shown
    assert own.config() is None


def test_a_point_that_is_not_at_the_fingertips(
    ros: FakeRos, start: Callable[..., Terminal]
) -> None:
    question = "Where is the point, as x y z in mm? [0 70 0]"
    terminal = start("setup")
    answer(
        terminal,
        ("Which one? [1/2/3]", "3"),
        ("Press Enter once all of that is done.", ""),
        ("stands still.", ""),
        ("What do you want to call the arm?", ""),
        ("in mm? [0]", ""),
        ("in mm? [32]", ""),
        ("[64]", ""),
        ("above the table? [0]", "-10"),
        ("How many grams may it carry", "100"),
        ("may a joint turn at most?", ""),
        ("faster, in degrees a second", ""),
        ("points out of the gripper?", ""),
        ("do the fingers close?", ""),
        (question, "0 20 0"),
    )
    terminal.until("the fingers end 50 mm beyond that point")
    answer(terminal, ("right all the same?", "no"), ("points out", ""), ("fingers close?", ""))
    answer(terminal, (question, "0 0 seventy"))
    terminal.until("three numbers with spaces")
    answer(terminal, (question, ""), ("Does it look and move like yours?", "yes"))
    assert terminal.ends() == 0, terminal.shown


def test_a_home_pose_under_the_table(ros: FakeRos, start: Callable[..., Terminal]) -> None:
    terminal = start("setup", "--arm", "ros2")
    answer(terminal, ("Press Enter once all of that is done.", ""), ("stands still.", ""))
    answer(terminal, ("call the arm?", ""), ("in mm? [0]", ""), ("in mm? [32]", ""), ("[64]", ""))
    answer(terminal, ("above the table? [0]", "-300"), ("grams", "100"), ("at most?", ""))
    answer(terminal, ("a second", ""), ("points out", ""), ("close?", ""), ("x y z", ""))
    assert terminal.ends() == 4, terminal.shown
    assert "home pose isn't safe, because the shoulder link would touch the" in terminal.shown
    assert "Choose another home pose" in " ".join(terminal.shown.split())
    assert own.config() is None


def test_controllers_that_do_not_fit(ros: FakeRos, start: Callable[..., Terminal]) -> None:
    ros.active = False
    terminal = start("setup", "--arm", "ros2")
    answer(terminal, ("Press Enter once all of that is done.", ""))
    assert terminal.ends() == 4
    assert "no controller for the arm that ropaca could use" in " ".join(terminal.shown.split())
    assert (
        "arm: joint_trajectory_controller/JointTrajectoryController, not active" in terminal.shown
    )


def test_without_the_bridge(home: Path, start: Callable[..., Terminal]) -> None:
    terminal = start("setup", "--arm", "ros2")
    answer(terminal, ("Press Enter once all of that is done.", ""))
    assert terminal.ends() == 4
    assert "`ros2 run ropaca_ros bridge`" in " ".join(terminal.shown.split())
