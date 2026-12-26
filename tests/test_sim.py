import contextlib
import gc
import json
import socket
import urllib.request
import weakref
from collections.abc import Iterator
from pathlib import Path

import mujoco
import numpy as np
import pytest

from ropaca import frames
from ropaca.objects import COLOURS
from ropaca.protocol import SceneObject
from ropaca.robot import Robot
from ropaca.sim import Simulation, viewer
from ropaca.types import Array, JointTargets
from test_robot import copy

THINGS = (
    SceneObject(
        name="red cube 1",
        colour="red",
        shape="cube",
        position=(0.20, 0.08, 0.0125),
        size=(0.025, 0.025, 0.025),
        turn=0.4,
    ),
    SceneObject(
        name="blue block 1",
        colour="blue",
        shape="block",
        position=(0.25, -0.12, 0.0125),
        size=(0.05, 0.025, 0.025),
        turn=1.0,
    ),
    SceneObject(
        name="green ball 1",
        colour="green",
        shape="ball",
        position=(0.30, 0.02, 0.015),
        size=(0.03, 0.03, 0.03),
    ),
)


@pytest.fixture
def simulation(sketch: Robot) -> Iterator[Simulation]:
    simulation = Simulation(sketch, THINGS, seed=1)
    simulation.connect()
    simulation.enable()
    yield simulation
    simulation.disconnect()


@pytest.mark.rendering
def test_a_forgotten_simulation_is_cleared_up_at_once(sketch: Robot) -> None:
    """And not whenever Python likes, on a thread where that would hang. See SimulatedCamera."""
    simulation = Simulation(sketch)
    simulation.cameras["front"].take()
    gone = weakref.ref(simulation)
    gc.disable()
    try:
        del simulation
        assert gone() is None
    finally:
        gc.enable()


def move(simulation: Simulation, joints: Array, gripper: float, ticks: int = 100) -> None:
    before = simulation.read()
    for i in range(1, ticks + 1):
        part = min(1, 1.5 * i / ticks)  # arrive early, and then hold still
        there = before.joints + part * (joints - before.joints)
        simulation.write(JointTargets(there, before.gripper + part * (gripper - before.gripper)))


def test_the_arm_starts_at_home_and_goes_where_it_is_told(
    simulation: Simulation, sketch: Robot
) -> None:
    assert simulation.read().joints == pytest.approx(sketch.home)
    joints = sketch.home + np.radians([40, 10, -20, 15, 90])
    move(simulation, joints, 1)
    state = simulation.read()
    assert state.time == pytest.approx(2)
    assert state.joints == pytest.approx(joints, abs=np.radians(0.2))
    assert state.gripper == pytest.approx(1, abs=0.02)
    assert not state.estimated


def test_things_stay_where_they_were_put(simulation: Simulation, sketch: Robot) -> None:
    move(simulation, sketch.home, 0, ticks=250)
    for thing in THINGS:
        now = simulation.truth()[thing.name]
        assert now.position == pytest.approx(thing.position, abs=0.001), thing.name
        assert now.rotation is not None
        length = frames.matrix(now.rotation)[:, 0]
        assert np.arctan2(length[1], length[0]) == pytest.approx(thing.turn, abs=0.01), thing.name


def test_the_same_seed_gives_the_same_run(sketch: Robot) -> None:
    def run(seed: int) -> list[float]:
        simulation = Simulation(sketch, THINGS, seed=seed)
        simulation.connect()
        simulation.enable()
        # Into the cube, so that the friction matters.
        move(simulation, np.radians([22, 40, 45, 5, 0]), 0.2)
        return [*simulation.read().joints, *simulation.truth()["red cube 1"].position]

    assert run(5) == run(5)
    assert run(5) != run(6)


def test_a_released_arm_does_not_move_until_it_is_enabled(
    simulation: Simulation, sketch: Robot
) -> None:
    away = sketch.home + 0.3
    simulation.stop("release")
    move(simulation, away, 0)
    assert simulation.read().joints == pytest.approx(sketch.home, abs=0.01)
    simulation.enable()
    move(simulation, away, 0)
    assert simulation.read().joints == pytest.approx(away, abs=0.01)


def test_stopping_holds_the_position_it_has_and_not_the_one_it_wanted(
    simulation: Simulation, sketch: Robot
) -> None:
    for _ in range(10):
        simulation.write(JointTargets(sketch.home + 0.5, 0))
    simulation.stop("hold")
    assert simulation.data.ctrl[:5] == pytest.approx(simulation.read().joints)


def test_an_arm_whose_model_has_motors_that_push(tmp_path: Path) -> None:
    pushes = '<actuator><motor joint="waist"/><motor joint="left_finger"/></actuator></mujoco>'
    robot = Robot.load(copy(tmp_path, ("</mujoco>", pushes), file="arm.xml"))
    simulation = Simulation(robot)
    simulation.connect()
    simulation.enable()
    joints = robot.home + 0.3
    move(simulation, joints, 0.5)
    assert simulation.model.nu == 6
    assert simulation.read().joints == pytest.approx(joints, abs=0.005)


@pytest.mark.parametrize(
    "changes",
    [
        [],
        [  # the base isn't a part of its own, and what turns on it has no name
            ('<body name="foot" pos="0 0.03 0.01">', '<frame pos="0 0.03 0.01">'),
            ("</body>\n  </worldbody>", "</frame>\n  </worldbody>"),
            ('<body name="turret" ', "<body "),
        ],
    ],
    ids=["a body", "no body"],
)
def test_an_arm_turns_on_a_base_that_it_overlaps(
    tmp_path: Path, changes: list[tuple[str, str]]
) -> None:
    higher = ('size="0.045 0.02" pos="0 0 0.02"', 'size="0.045 0.02" pos="0 0 0.028"')
    robot = Robot.load(copy(tmp_path, higher, *changes, file="arm.xml"))
    simulation = Simulation(robot)
    simulation.connect()
    simulation.enable()
    joints = robot.home + np.array([1, 0, 0, 0, 0])
    move(simulation, joints, 0)
    assert simulation.read().joints == pytest.approx(joints, abs=0.005)


def test_a_hand_whose_own_motor_pulls_on_both_fingers(tmp_path: Path) -> None:
    """It is told a number from 0 to 255, and is stronger than the motor that we would add."""
    hand = """
      <tendon><fixed name="both">
        <joint joint="left_finger" coef="0.5"/><joint joint="right_finger" coef="0.5"/>
      </fixed></tendon>
      <actuator><general tendon="both" biastype="affine" ctrlrange="0 255" forcerange="-70 70"
        gainprm="0.025" biasprm="-0.2 -200 -10"/></actuator>
    </mujoco>"""
    robot = Robot.load(copy(tmp_path, ("</mujoco>", hand), file="arm.xml"))
    simulation = Simulation(robot)
    simulation.connect()
    simulation.enable()
    assert simulation.model.actuator(robot.gripper).forcerange[1] == 70
    for opening in (0.6, 1, 0):
        move(simulation, robot.home, opening)
        assert simulation.read().gripper == pytest.approx(opening, abs=0.02)
    move(simulation, robot.home, 0.5, ticks=5)
    simulation.stop("hold")
    assert robot.finger(simulation.read().gripper) * 200 == pytest.approx(
        0.025 * simulation.data.ctrl[0] - 0.2, abs=0.01
    )


def test_the_simulation_says_so_when_it_breaks_down(simulation: Simulation) -> None:
    simulation.data.qvel[:] = 1e12
    with pytest.raises(RuntimeError, match="broke down"):
        move(simulation, simulation.robot.home, 0, ticks=5)


@pytest.mark.rendering
def test_objects_are_where_the_camera_sees_them(simulation: Simulation) -> None:
    """If this fails, the lens or the camera's place is wrong, and so is every measurement."""
    view = simulation.cameras["front"].take()
    assert view.image.shape == (480, 640, 3)
    for thing in THINGS:
        point = view.rotation.T @ (np.array(thing.position) - view.position)
        column = view.lens.cx + view.lens.fx * point[0] / point[2]
        row = view.lens.cy + view.lens.fy * point[1] / point[2]

        channel = {"red": 0, "green": 1, "blue": 2}[thing.colour]
        others = [other for other in range(3) if other != channel]
        picture = view.image.astype(float)
        strong = picture[..., channel] > 1.4 * picture[..., others].max(axis=2)
        rows, columns = np.nonzero(strong)
        near = np.hypot(rows - row, columns - column) < 40
        # We see the top and the front of a cube, so the middle of what we see isn't quite its own.
        assert columns[near].mean() == pytest.approx(column, abs=2), thing.name
        assert rows[near].mean() == pytest.approx(row, abs=4), thing.name


@pytest.mark.rendering
def test_pictures_differ_only_by_noise_and_repeat_with_the_seed(sketch: Robot) -> None:
    def take() -> list[Array]:
        simulation = Simulation(sketch, THINGS, seed=3)
        simulation.connect()
        images = [simulation.cameras["front"].take().image.astype(float) for _ in range(2)]
        simulation.disconnect()
        return images

    first, second = take()
    assert 2 < (first - second).std() < 7
    assert (take()[0] == first).all()


@pytest.mark.rendering
def test_a_picture_for_people_with_every_colour(sketch: Robot) -> None:
    things = [
        SceneObject(
            name=colour,
            colour=colour,
            shape="ball",
            position=(0.25, 0.06 * i - 0.15, 0.015),
            size=(0.03, 0.03, 0.03),
        )
        for i, colour in enumerate(COLOURS)
    ]
    simulation = Simulation(sketch, things)
    simulation.connect()
    picture = simulation.picture(640, 480)
    assert picture.shape == (480, 640, 3)
    assert picture.std() > 20
    simulation.disconnect()


def test_the_live_page_is_private_and_changes_nothing(
    simulation: Simulation, sketch: Robot, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(viewer, "PATIENCE", 1.0)
    addresses: list[str] = []
    with (
        viewer.LiveView(addresses.append, open_browser=False) as page,
        page.watch(simulation),
    ):
        (address,) = addresses
        with urllib.request.urlopen(address, timeout=5) as page:  # noqa: S310 - our own page
            assert page.status == 200
        # Nobody else on the network can open it. Asking for the way there sends nothing.
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as way, contextlib.suppress(OSError):
            way.connect(("192.0.2.1", 9))
            door = way.getsockname()[0], int(address.rpartition(":")[2])
            with pytest.raises(OSError, match=r"refused|timed out"):
                socket.create_connection(door, timeout=2).close()
        move(simulation, sketch.home + 0.2, 0, ticks=10)
    alone = Simulation(sketch, THINGS, seed=1)
    alone.connect()
    alone.enable()
    move(alone, sketch.home + 0.2, 0, ticks=10)
    assert (alone.data.qpos == simulation.data.qpos).all()
    assert json.dumps(addresses).count("localhost") == 1


def test_the_table_has_the_height_that_everything_assumes(simulation: Simulation) -> None:
    table = simulation.model.geom("table")
    assert table.pos[2] + table.size[2] == pytest.approx(0)
    assert simulation.model.opt.timestep * 4 == pytest.approx(0.02)
    assert mujoco.mj_id2name(simulation.model, mujoco.mjtObj.mjOBJ_CAMERA, 0) == "camera/front"
