"""`ropaca ros`: programs in ROS see a ropaca arm, and move it if they may. ROS is played, but the
bridge's server and the connection to it are real."""

import math
import signal
import threading
from collections.abc import Callable, Iterator
from contextlib import nullcontext
from pathlib import Path
from typing import Any

import mujoco
import numpy as np
import pytest
from ropaca_ros.offering import Offering, Order
from ropaca_ros.server import Server

from boards import BoardArm
from conftest import changed_skill
from ropaca import recorder
from ropaca.bridge import Point
from ropaca.cli.offering import NOBODY_MEASURED, Trajectory, offer
from ropaca.robot import Robot
from ropaca.types import now
from rosarm import ArmInRos
from terminal import Terminal

SKETCH = str(Path(__file__).parent / "arms/sketch")


class Watching:
    """The stand-in for ROS: it only keeps what it hears."""

    def __init__(self) -> None:
        self.offer: dict[str, Any] = {}
        self.arm: Offering | None = None
        self.changed = threading.Condition()
        self.seen: list[list[float]] = []

    def show(self, offer: dict[str, Any], arm: Offering) -> None:
        with self.changed:
            self.offer, self.arm = offer, arm
            self.changed.notify_all()

    def publish(self, joints: list[float], gripper: float) -> None:
        with self.changed:
            self.seen.append([*joints, gripper])
            self.changed.notify_all()

    def hide(self) -> None:
        with self.changed:
            self.arm = None
            self.changed.notify_all()

    def until(self, what: Callable[[], object], seconds: float = 30) -> None:
        with self.changed:
            assert self.changed.wait_for(what, seconds)

    def move(self, *points: tuple[float, list[float]], cancel_after: float = 0) -> Order:
        """Each point has a time and the angles in degrees."""
        assert self.arm
        asked = [
            {"time": time, "joints": np.radians(joints).tolist(), "speeds": []}
            for time, joints in points
        ]
        order: Order = self.arm.order("follow", points=asked)
        until = now() + cancel_after if cancel_after else math.inf
        order.wait(lambda: now() > until)
        return order

    def run(
        self,
        name: str,
        params: dict[str, Any],
        heard: list[str] | None = None,
        cancel_after: float = math.inf,
    ) -> Order:
        assert self.arm
        tell = (lambda text: None) if heard is None else heard.append
        order: Order = self.arm.order("run", tell, skill=name, params=params)
        until = now() + cancel_after
        order.wait(lambda: now() > until)
        return order

    @property
    def place(self) -> list[float]:
        return list(np.degrees(self.seen[-1][:-1]))


@pytest.fixture
def ros(home: Path) -> Iterator[Watching]:
    ros = Watching()
    with Server(lambda kind, say: Offering(ros, say), "jazzy", home) as server:
        threading.Thread(target=server.serve_forever, args=(0.02,), daemon=True).start()
        yield ros
        server.shutdown()


def test_ros_watches(ros: Watching, start: Callable[..., Terminal], sketch: Robot) -> None:
    program = start("ros", "--sim", "--headless", "--arm", SKETCH)
    program.until("ROS can only watch it")
    ros.until(lambda: len(ros.seen) > 20)
    assert ros.offer["name"] == "Sketch test arm"
    assert (ros.offer["simulated"], ros.offer["estimated"], ros.offer["moves"]) == (1, 0, 0)
    assert mujoco.MjSpec.from_string(ros.offer["urdf"]).joint("elbow")
    assert ros.offer["joints"] == [joint.name for joint in sketch.profile.joints]
    assert ros.place == pytest.approx([0, 0, 0, 90, 0], abs=0.5)
    program.program.send_signal(signal.SIGINT)
    ros.until(lambda: ros.arm is None)
    assert program.ends() == 0, program.shown


def test_ros_moves_it(ros: Watching, start: Callable[..., Terminal]) -> None:
    home, there = [0.0, 0, 0, 90, 0], [30.0, 10, -10, 80, 20]
    program = start("ros", "--sim", "--headless", "--arm", SKETCH, "--allow-moves", "--speed", "1")
    program.until("ROS has no login")
    ros.until(lambda: ros.arm)

    order = ros.move((0, home), (1, [15, 5, -5, 85, 10]), (2, there))
    assert (order.success, order.why) == (True, "")
    assert ros.place == pytest.approx(there, abs=0.5)

    # What isn't safe is refused before anything moves, and says why.
    before = len(ros.seen)
    for points, why in (
        ([(3.0, [0, 95, 30, 60, 0])], "seconds after it begins: The arm holds back, because the"),
        ([(0.2, home)], "goes slower than it was asked to"),
        ([(0.0, home), (2.0, there)], "It begins 30 degrees away from where the arm is"),
        ([(1.0, [0.0, 0, 0])], "It is for 3 joints, and this arm has 5"),
    ):
        order = ros.move(*points)
        assert (order.success, order.code) == (False, "collision_risk")
        assert why in order.why
    assert np.ptp(ros.seen[before:], axis=0) == pytest.approx(0, abs=1e-3)

    # It stops in the middle, and can go on after that.
    order = ros.move((2, [-30, 0, 0, 90, 0]), cancel_after=1)
    assert (order.code, order.why) == ("stopped_by_user", "ROS has cancelled it.")
    assert -25 < ros.place[0] < 25
    order = ros.move((2, home))
    assert (order.success, order.why) == (True, "")
    assert ros.place == pytest.approx(home, abs=0.5)

    ros.until(lambda: ros.arm)
    program.program.send_signal(signal.SIGINT)
    assert program.ends() == 0, program.shown


def test_ros_changes_its_mind(ros: Watching, start: Callable[..., Terminal]) -> None:
    """The next movement waits already when the arm is stopped, so it has to brake first."""
    home, there = [0.0, 0, 0, 90, 0], [-30.0, 0, 0, 90, 0]
    program = start("ros", "--sim", "--headless", "--arm", SKETCH, "--allow-moves", "--speed", "1")
    program.until("ROS has no login")
    ros.until(lambda: ros.arm)
    assert ros.arm

    for _ in range(3):
        assert ros.move((2, home)).success
        orders = [
            ros.arm.order("follow", points=[{"time": time, "joints": joints, "speeds": []}])
            for time, joints in ((1, np.radians(there).tolist()), (2, np.radians(home).tolist()))
        ]
        ros.until(lambda: ros.place[0] < -12)
        orders[0].cancel()
        for order in orders:
            order.wait()
        assert orders[0].code == "stopped_by_user"
        assert (orders[1].success, orders[1].why) == (True, "")
        assert ros.place == pytest.approx(home, abs=0.5)
    program.program.send_signal(signal.SIGINT)
    assert program.ends() == 0, program.shown


def test_ros_starts_robot_skills(ros: Watching, start: Callable[..., Terminal]) -> None:
    program = start("ros", "--sim", "--headless", "--arm", "so101", "--allow-moves", "--speed", "1")
    program.until("run_skill")
    ros.until(lambda: ros.arm)
    assert {"wave", "pick-cube"} <= {each["name"] for each in ros.offer["skills"]}
    assert ros.move((1.5, [20.0, 0, 0, 90, 0])).success  # so that it has to go home first

    heard: list[str] = []
    order = ros.run("wave", {"times": 1}, heard)
    assert (order.success, order.code) == (True, "")
    assert order.why == "In simulation: It worked."
    assert heard
    assert recorder.load(1).simulated
    assert np.ptp(ros.seen[-100:], axis=0).max() > 0.2  # ROS saw it wave

    for name, params, code, why in (
        ("wave", {"times": 1000}, "wrong_params", "The option times of wave is wrong."),
        ("wave", {"often": 3}, "wrong_params", "wave has no option called often."),
        (
            "pick-cube",
            {},
            "wrong_params",
            "option object of pick-cube is wrong. It is missing.",
        ),
        ("juggle", {}, "wrong_skill", "There is no skill called `juggle`"),
    ):
        order = ros.run(name, params)
        assert (order.success, order.code) == (False, code)
        assert why in order.why

    # Whoever stands next to the arm reads this terminal. So ROS can't write there what it likes.
    ros.run("juggle\x1b[2J\nThe motors are off.", {})
    program.until("The motors are off.")
    assert "\x1b[2J" not in program.shown
    assert "\nThe motors are off." not in program.shown

    order = ros.run("wave", {"times": 5}, cancel_after=3)
    assert (order.code, order.why) == ("stopped_by_user", "ROS has cancelled it.")
    assert ros.move((1, ros.place)).success  # and the arm is there for the next one
    program.program.send_signal(signal.SIGINT)
    assert program.ends() == 0, program.shown


def test_ros_starts_nothing_by_its_path(
    ros: Watching, start: Callable[..., Terminal], tmp_path: Path
) -> None:
    """Or else whoever is in the network could run any program that lies on this computer."""
    code = changed_skill(tmp_path / "x", "wave", file="skill.py")
    trace = tmp_path / "it-ran"
    skill = Path(code) / "skill.py"
    skill.write_text(f"open({str(trace)!r}, 'w')\n{skill.read_text()}")
    program = start("ros", "--sim", "--headless", "--arm", "so101", "--allow-moves", "--speed", "1")
    program.until("run_skill")
    ros.until(lambda: ros.arm)
    order = ros.run(code, {"times": 1})
    assert not trace.exists()
    assert (order.success, order.code) == (False, "wrong_skill")


def test_an_arm_that_cannot_do_it(ros: Watching, start: Callable[..., Terminal]) -> None:
    program = start("ros", "--sim", "--headless", "--arm", "koch", "--allow-moves")
    program.until("run_skill")
    ros.until(lambda: ros.arm)
    order = ros.run("pick-cube", {"object": "red cube"})
    assert order.code == "not_compatible"
    assert "reach: can't work straight down beyond 23 cm (needs 30 cm)" in order.why


def test_the_bridge_ends(home: Path, start: Callable[..., Terminal]) -> None:
    ros = Watching()
    with Server(lambda kind, say: Offering(ros, say), "jazzy", home) as server:
        threading.Thread(target=server.serve_forever, args=(0.02,), daemon=True).start()
        program = start("ros", "--sim", "--headless", "--arm", SKETCH, "--allow-moves")
        program.until("Ctrl+C ends this")
        assert ros.arm
        ros.arm._say.__self__.connection.shutdown(2)  # as if it had crashed
        assert program.ends() == 4
        server.shutdown()
    assert "The bridge to ROS has ended, so the arm has stopped." in program.shown


def test_an_arm_that_does_not_know_where_it_is(
    ros: Watching, homemade: BoardArm, start: Callable[..., Terminal]
) -> None:
    watching = start("ros")
    assert watching.ends() == 4
    assert "so there is nothing to watch" in " ".join(watching.shown.split())

    program = start("ros", "--allow-moves", "--speed", "0.5")
    program.until("Press Enter")
    program.type("\n")
    program.until('Type "go"')
    assert "This one is real" in program.shown
    assert ros.arm is None
    program.type("go\n")
    ros.until(lambda: ros.arm)
    assert ros.offer["estimated"]
    assert not ros.offer["simulated"]
    ros.until(lambda: ros.seen)
    there = ros.place
    order = ros.move((1.5, [there[0] + 15, *there[1:]]))
    assert (order.success, order.why) == (True, NOBODY_MEASURED)
    order = ros.run("wave", {"times": 1})  # nobody has ever seen it do that
    assert order.code == "not_confirmed"
    assert "Run `ropaca run wave` once" in order.why
    program.type(" ")
    assert program.ends() == 0, program.shown


def test_one_that_is_in_ros_already(sketch: Robot) -> None:
    robot = ArmInRos.like(sketch).robot
    with pytest.raises(ValueError, match="runs in ROS already"):
        offer("an-arm", robot, None, threading.Event(), nullcontext, moves=True, speed=1)


# --- The curve through the points -----------------------------------------------------------------


def points(*rows: tuple[float, float, float | None]) -> list[Point]:
    return [
        Point(time=time, joints=(place,), speeds=() if speed is None else (speed,))
        for time, place, speed in rows
    ]


@pytest.mark.parametrize("speeds", [True, False])
def test_it_goes_through_all_points(speeds: bool) -> None:
    rows = [(0.0, 0.0, 0.0), (1.0, 1.0, 0.8), (3.0, 1.5, 0.0)]
    path = Trajectory(points(*((t, x, v if speeds else None) for t, x, v in rows)), np.zeros(1))
    assert path.duration == 3
    assert [path.at(t)[0] for t, _, _ in rows] == pytest.approx([x for _, x, _ in rows])
    assert path.at(99) == path.at(3)
    # It has no corners, and begins and ends at rest.
    speed = np.diff([path.at(t)[0] for t in np.arange(0, 3.01, 0.01)]) / 0.01
    assert speed[[0, -1]] == pytest.approx(0, abs=0.05)
    assert np.abs(np.diff(speed)).max() < 0.1


def test_it_begins_where_the_arm_is() -> None:
    path = Trajectory(points((0, 0, 0), (2, 1, 0)), np.array([0.05]))
    assert (path.at(0)[0], path.at(2)[0]) == pytest.approx((0.05, 1))
    later = Trajectory(points((2, 1, None)), np.array([0.4]))
    assert (later.at(0)[0], later.at(1)[0], later.at(2)[0]) == pytest.approx((0.4, 0.7, 1))
