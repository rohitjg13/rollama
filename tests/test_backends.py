"""What every kind of arm has to do, simulated or not. A new backend only needs a new `Rig`."""

from collections.abc import Callable, Iterator
from dataclasses import dataclass

import mujoco
import numpy as np
import pytest

from boards import BoardArm
from ropaca.robot import Robot
from ropaca.safety import SafetyLayer, State
from ropaca.serial_bus import SerialBus
from ropaca.sim import Simulation, scene
from ropaca.types import TICK, Array, Backend, JointTargets
from rosarm import ArmInRos
from servos import ServoArm


@dataclass
class Rig:
    backend: Backend
    robot: Robot
    simulated: bool
    wait: Callable[[float], None]  # let so many seconds pass without a word to the arm
    writing_takes_a_tick: bool
    estimated: bool = False
    stops_within: float = 0.03  # radians, when it is told to stop at 1 radian a second

    def write(self, joints: Array, gripper: float = 0) -> None:
        self.backend.write(JointTargets(joints, gripper))
        if not self.writing_takes_a_tick:
            self.wait(TICK)

    def move(self, joints: Array, gripper: float = 0, ticks: int = 100) -> None:
        """Arrive early, and then hold still."""
        before = self.backend.read()
        for i in range(1, ticks + 1):
            part = min(1, 1.5 * i / ticks)
            self.write(
                before.joints + part * (joints - before.joints),
                before.gripper + part * (gripper - before.gripper),
            )


def simulated(sketch: Robot) -> Rig:
    simulation = Simulation(sketch)

    def wait(seconds: float) -> None:
        mujoco.mj_step(simulation.model, simulation.data, nstep=round(seconds / scene.STEP))

    return Rig(simulation, sketch, True, wait, writing_takes_a_tick=True)


def of_servos(sketch: Robot) -> Rig:
    arm = ServoArm.like(sketch)
    backend = SerialBus(
        arm.robot,
        "/dev/fake",
        arm.encoders,
        open_port=lambda name: arm.servos,
        clock=arm.servos.clock,
    )
    return Rig(backend, arm.robot, False, arm.servos.clock.sleep, writing_takes_a_tick=False)


def of_hobby_servos(sketch: Robot) -> Rig:
    arm = BoardArm.like(sketch)
    wait = arm.board.clock.sleep
    return Rig(arm.backend, arm.robot, False, wait, writing_takes_a_tick=False, estimated=True)


def in_ros(sketch: Robot) -> Rig:
    arm = ArmInRos.like(sketch)
    # It brakes along its path instead of stopping dead, and is one tick behind.
    wait = arm.ros.clock.sleep
    return Rig(arm.backend, arm.robot, False, wait, writing_takes_a_tick=False, stops_within=0.05)


@pytest.fixture(params=[simulated, of_servos, of_hobby_servos, in_ros])
def rig(request: pytest.FixtureRequest, sketch: Robot) -> Iterator[Rig]:
    rig: Rig = request.param(sketch)
    yield rig
    rig.backend.disconnect()


@pytest.fixture
def ready(rig: Rig) -> Rig:
    rig.backend.connect()
    rig.backend.enable()
    return rig


AWAY = np.radians([40, 10, -20, -15, 90])


def test_it_says_what_it_is(rig: Rig) -> None:
    info = rig.backend.connect()
    assert info.simulated == rig.simulated
    assert rig.robot.profile.display_name in info.description


def test_connecting_does_not_switch_the_motors_on(rig: Rig) -> None:
    rig.backend.connect()
    before = rig.backend.read()
    assert before.joints == pytest.approx(rig.robot.home, abs=0.01)
    for _ in range(5):
        rig.write(rig.robot.home + 0.5, 1)
    after = rig.backend.read()
    assert after.joints == pytest.approx(before.joints, abs=0.01)


def test_switching_the_motors_on_moves_nothing(rig: Rig) -> None:
    rig.backend.connect()
    before = rig.backend.read()
    rig.backend.enable()
    rig.wait(0.5)
    after = rig.backend.read()
    assert after.joints == pytest.approx(before.joints, abs=0.01)
    assert after.gripper == pytest.approx(before.gripper, abs=0.02)


def test_it_goes_where_it_is_told(ready: Rig) -> None:
    start = ready.backend.read().time
    for joints, gripper in ((ready.robot.home + AWAY, 1.0), (ready.robot.home, 0.5)):
        ready.move(joints, gripper)
        state = ready.backend.read()
        assert state.joints == pytest.approx(joints, abs=np.radians(0.2))
        assert state.gripper == pytest.approx(gripper, abs=0.02)
    assert state.estimated == ready.estimated
    assert not state.problems
    assert state.time - start == pytest.approx(200 * TICK, rel=0.15)


def test_a_reading_does_not_change_later(ready: Rig) -> None:
    before = ready.backend.read()
    kept = before.joints.copy()
    ready.move(ready.robot.home + AWAY, 1)
    assert (before.joints == kept).all()


def test_a_stop_holds_the_arm_where_it_is(ready: Rig) -> None:
    for i in range(1, 31):
        ready.write(ready.robot.home + 0.02 * i)
    before = ready.backend.read().joints
    assert (before > ready.robot.home + 0.3).all()  # it is on its way, and behind its target
    ready.backend.stop("hold")
    ready.wait(1)
    after = ready.backend.read().joints
    assert after == pytest.approx(before, abs=ready.stops_within)
    ready.wait(1)
    assert ready.backend.read().joints == pytest.approx(after, abs=0.001)


def test_a_released_arm_does_not_move_until_it_is_enabled(ready: Rig) -> None:
    ready.backend.stop("release")
    ready.move(ready.robot.home + 0.3)
    assert ready.backend.read().joints == pytest.approx(ready.robot.home, abs=0.01)
    ready.backend.enable()
    ready.move(ready.robot.home + 0.3)
    assert ready.backend.read().joints == pytest.approx(ready.robot.home + 0.3, abs=0.01)


def test_disconnecting_twice(ready: Rig) -> None:
    ready.backend.disconnect()
    ready.backend.disconnect()


def test_a_whole_movement_through_the_safety_layer(rig: Rig) -> None:
    said: list[str] = []
    layer = SafetyLayer(rig.backend, rig.robot, on_event=said.append)
    layer.connect()
    layer.enable()
    there = rig.robot.home + 0.5 * AWAY
    slowly = (1 - np.cos(np.linspace(0, np.pi, 100))) / 2
    for part in (*slowly, *np.ones(50), *slowly[::-1], *np.zeros(50)):
        layer.send(JointTargets(rig.robot.home + part * (there - rig.robot.home), part))
        if not rig.writing_takes_a_tick:
            rig.wait(TICK)
        layer.read()
    assert layer.read().joints == pytest.approx(rig.robot.home, abs=0.01)
    assert layer.state is State.running
    layer.stop()
    assert said == ["The arm holds its position."]
    layer.disconnect()
