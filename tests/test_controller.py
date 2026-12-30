"""The control loop, with a stand-in for the safety layer and the arm behind it."""

import os
import sys
import threading
import time
from collections.abc import Callable, Iterator
from typing import cast

import numpy as np
import pytest

from ropaca.kinematics import Motion
from ropaca.protocol import Refused
from ropaca.runtime import controller as controller_module
from ropaca.runtime.controller import Controller
from ropaca.safety import SafetyLayer, SafetyStop
from ropaca.types import TICK, Array, JointTargets, RobotState


class FakeLayer:
    """An arm that follows at once, and writes down when it was told what."""

    def __init__(self) -> None:
        self.at = JointTargets(np.zeros(2), 1.0)
        self.now = 0.0
        self.when: list[float] = []
        self.sent: list[JointTargets] = []
        self.stops = 0
        self.faults: list[str] = []
        self.before_send: Callable[[JointTargets], JointTargets] = lambda targets: targets
        self.closest = 0.0  # something between the fingers keeps them this far open
        self.short = 0.0  # it hangs this far below its command, and less after each tick

    def read(self) -> RobotState:
        joints = self.at.joints - self.short
        return RobotState(self.now, joints, max(self.at.gripper, self.closest))

    def send(self, targets: JointTargets) -> JointTargets:
        self.when.append(time.monotonic())
        self.at = self.before_send(targets)
        self.sent.append(self.at)
        self.now += TICK
        self.short *= 0.98
        return self.at

    def stop(self) -> None:
        self.stops += 1

    def fault(self, code: str, why: str) -> None:
        self.faults.append(why)

    def obstacle(self, joints: Array, gripper: float) -> str | None:
        return "the hand would touch the table"


class Ramp:
    """One radian in one second."""

    duration = 1.0

    def at(self, time: float) -> Array:
        return np.array([time, 0.0])


RAMP = cast(Motion, Ramp())


@pytest.fixture
def layer() -> FakeLayer:
    return FakeLayer()


@pytest.fixture(params=[False, True], ids=["lockstep", "live"])
def controller(layer: FakeLayer, request: pytest.FixtureRequest) -> Iterator[Controller]:
    with make(layer, live=request.param) as controller:
        yield controller


def make(
    layer: FakeLayer, live: bool, limit: float = 60, stop: threading.Event | None = None
) -> Controller:
    return Controller(
        cast(SafetyLayer, layer),
        live=live,
        limit=limit,
        stop=stop or threading.Event(),
        on_tick=lambda state, sent: None,
    )


def test_a_movement_is_followed_to_its_end(controller: Controller, layer: FakeLayer) -> None:
    controller.follow(RAMP)
    moving = [targets.joints[0] for targets in layer.sent if targets.joints[0] > 0]
    steps = np.diff([0, *moving])
    assert controller.sent.joints[0] == pytest.approx(1)
    assert steps.max() == pytest.approx(TICK)  # never two steps at once
    assert (steps >= 0).all()


def test_it_knows_where_the_arm_was_a_moment_ago(layer: FakeLayer) -> None:
    """A camera's picture is older than what the arm says."""
    with make(layer, live=False) as controller:
        controller.follow(RAMP)
        now = controller.state.time
        assert controller.at(now) is controller.state
        assert controller.at(now - 0.1).time == pytest.approx(now - 0.1)
        assert controller.at(0).time == pytest.approx(now - 0.5, abs=TICK)  # it forgets the rest


def test_a_movement_ends_when_the_arm_is_there(layer: FakeLayer) -> None:
    with make(layer, live=False) as controller:
        layer.short = 0.03
        controller.follow(RAMP)
        assert controller.state.joints == pytest.approx([1, 0], abs=np.radians(0.25))
        assert controller.state.time > 1.5
        layer.short = 0.2  # more than it can make up for in a second, so the skill has to go on
        before = controller.state.time
        controller.follow(RAMP)
        assert controller.state.time - before == pytest.approx(2)


def test_fingers_stop_at_what_they_hold(controller: Controller, layer: FakeLayer) -> None:
    layer.closest = 0.4
    controller.grip(0, seconds_to_close=0.5)
    assert controller.sent.gripper == 0
    assert controller.state.gripper == 0.4


def test_waiting_takes_the_time_of_the_arm(controller: Controller) -> None:
    before = controller.state.time
    controller.wait(0.5)
    assert controller.state.time - before == pytest.approx(0.5, abs=2.5 * TICK)


def test_time_runs_out(layer: FakeLayer) -> None:
    with make(layer, live=False, limit=0.5) as controller:
        with pytest.raises(Refused, match=r"after 0\.5 seconds") as caught:
            controller.wait(5)
        assert caught.value.code == "timeout"
        assert layer.now < 0.6
        with pytest.raises(Refused):  # and nothing gets it going again
            controller.follow(RAMP)
    assert layer.stops == 1


def test_an_arm_that_is_held_back_gives_up(controller: Controller, layer: FakeLayer) -> None:
    def hold_back(targets: JointTargets) -> JointTargets:
        return JointTargets(targets.joints.clip(max=0.3), targets.gripper)

    layer.before_send = hold_back
    with pytest.raises(Refused, match="because the hand would touch the table") as caught:
        controller.follow(RAMP)
    assert caught.value.code == "collision_risk"
    assert layer.stops == 1


@pytest.mark.parametrize("live", [False, True], ids=["lockstep", "live"])
def test_stop_works_in_the_middle_of_a_movement(layer: FakeLayer, live: bool) -> None:
    stop = threading.Event()
    pressed = 0.0

    def press(targets: JointTargets) -> JointTargets:
        nonlocal pressed
        if len(layer.sent) == 20:
            stop.set()
            pressed = time.monotonic()
        return targets

    layer.before_send = press
    with make(layer, live=live, stop=stop) as controller:
        with pytest.raises(Refused) as caught:
            controller.follow(RAMP)
        assert caught.value.code == "stopped_by_user"
        assert time.monotonic() - pressed < 0.1
    assert layer.stops == 1
    assert len(layer.sent) == 21  # nothing after that


def test_a_real_arm_is_held_while_the_skill_thinks(layer: FakeLayer) -> None:
    with make(layer, live=True) as controller:
        controller.follow(RAMP)
        before = len(layer.sent)
        time.sleep(0.3)  # the skill thinks
        assert len(layer.sent) - before >= 10
        assert layer.sent[-1].joints[0] == pytest.approx(1)


@pytest.mark.skipif(sys.platform == "win32", reason="its clock only goes on every 16 ms there")
def test_a_late_tick_never_makes_the_arm_jump(layer: FakeLayer) -> None:
    def dawdle(targets: JointTargets) -> JointTargets:
        if len(layer.sent) == 10:
            time.sleep(0.08)
        return targets

    layer.before_send = dawdle
    with make(layer, live=True) as controller:
        controller.follow(RAMP)
    assert np.diff([targets.joints[0] for targets in layer.sent]).max() == pytest.approx(TICK)
    # Nor do the commands that it missed all come at once.
    assert (np.diff(layer.when)[11:16] > TICK / 4).sum() >= 4


def test_a_computer_that_is_much_too_late_stops_the_arm(layer: FakeLayer) -> None:
    def dawdle(targets: JointTargets) -> JointTargets:
        time.sleep(0.2)
        return targets

    layer.before_send = dawdle
    with make(layer, live=True) as controller:
        time.sleep(0.5)
        controller.check()
    assert layer.faults
    assert "seconds late" in layer.faults[0]


def test_a_laptop_that_was_closed_stops_the_arm(
    layer: FakeLayer, monkeypatch: pytest.MonkeyPatch
) -> None:
    """While it sleeps, `time.monotonic` stands still, but the arm's own clock and `now` go on."""
    slept = 0.0
    monkeypatch.setattr(controller_module, "now", lambda: time.monotonic() + slept)
    with make(layer, live=True) as controller:
        controller.wait(0.1)
        slept = 60
        controller.wait(0.1)
    assert "60.0 seconds late" in layer.faults[0]


def test_a_driver_that_never_comes_back(layer: FakeLayer, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(controller_module, "PATIENCE", 0.1)
    free = threading.Event()

    def hang(targets: JointTargets) -> JointTargets:
        free.wait(10)
        return targets

    layer.before_send = hang
    start = time.monotonic()
    with pytest.raises(SafetyStop, match="Switch off its power"), make(layer, live=True) as moving:
        moving.follow(RAMP)
    assert time.monotonic() - start < 2
    free.set()


def test_whatever_goes_wrong_in_the_loop_reaches_the_skill(layer: FakeLayer) -> None:
    def unplug(targets: JointTargets) -> JointTargets:
        raise ConnectionError("The cable was pulled out.")

    layer.before_send = unplug
    with make(layer, live=True) as controller, pytest.raises(ConnectionError, match="cable"):
        controller.follow(RAMP)


@pytest.mark.skipif(sys.platform == "win32", reason="ropaca moves no real arm on Windows")
def test_the_loop_keeps_time_while_the_computer_works() -> None:
    """99% of the ticks of a real arm start within a quarter of a tick of when they should."""

    def on_time() -> float:
        layer = FakeLayer()
        with make(layer, live=True) as controller:
            until = time.monotonic() + 3
            while time.monotonic() < until:
                sum(i * i for i in range(10_000))  # like working out the next movement
            controller.check()
        return float((np.abs(np.diff(layer.when) - TICK) < TICK / 4).mean())

    # Another program can get in the way for a moment. A loop that is late by itself always is.
    shares: list[float] = []
    while len(shares) < 3 and max(shares, default=0) < 0.99:
        shares.append(on_time())
    if max(shares) < 0.99 and os.getloadavg()[0] > (os.cpu_count() or 1):
        pytest.skip("this computer is too busy to tell")
    assert max(shares) >= 0.99, shares
