import contextlib
import gc
import json
import math
import socket
import urllib.request
import weakref
from collections.abc import Iterator
from pathlib import Path

import mujoco
import numpy as np
import pytest
from mujoco.studio import messages, viewer_handle

from ropaca import frames
from ropaca.kinematics import Kinematics
from ropaca.objects import COLOURS
from ropaca.protocol import Pose, SceneObject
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
        # The hand sweeps the cube along, so that the friction matters.
        beside = Pose(position=(0.215, 0, 0.02), rotation=frames.pointing_down(0))
        joints = Kinematics(sketch).reach(beside, sketch.home)
        move(simulation, joints, 0.2)
        joints[0] += np.radians(40)
        move(simulation, joints, 0.2)
        x, y, z = simulation.truth()["red cube 1"].position
        assert math.dist((x, y), THINGS[0].position[:2]) > 0.02
        return [*simulation.read().joints, x, y, z]

    assert run(5) == run(5)
    assert run(5) != run(6)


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


def test_an_arm_with_paint_of_its_own_can_hold_a_pen(tmp_path: Path) -> None:
    """The model of the xArm 7 says of all its parts at once which material they have."""
    style = '<default class="white"><geom material="white"/></default>'
    changes = (
        ("<default>", '<asset><material name="white"/></asset><default>'),
        ("</default>\n  </default>", f"</default>{style}</default>"),
        ('<body name="hand"', '<body name="hand" childclass="white"'),
    )
    robot = Robot.load(copy(tmp_path, *changes, file="arm.xml"))
    size = (0.01, 0.01, 0.04)
    pen = SceneObject(name="red pen 1", colour="red", shape="pen", position=(0, 0, 0), size=size)
    assert Simulation(robot, [pen]).model.site("pen")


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


def test_the_page_opens_no_other_model(
    simulation: Simulation, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Another website can reach the page, and a model can name files anywhere on this computer."""
    monkeypatch.setattr(viewer, "PATIENCE", 0.0)
    opened: list[str] = []

    def load(path: str) -> None:
        opened.append(path)
        raise ValueError

    monkeypatch.setattr(viewer_handle.parser, "load", load)
    (tmp_path / "other.xml").write_text("<mujoco/>")
    with (
        viewer.LiveView(lambda address: None, open_browser=False) as page,
        page.watch(simulation),
    ):
        # What MuJoCo does with a file that is dropped on the page.
        dropped = messages.LoadModelEvent(path=str(tmp_path / "other.xml"))
        page._page.viewer.send_to_sim(dropped)
        for _ in range(5):
            simulation.after_tick()
    assert opened == []


def test_the_page_says_nothing_when_the_next_simulation_begins(
    simulation: Simulation,
    sketch: Robot,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(viewer, "PATIENCE", 0.5)
    with viewer.LiveView(lambda address: None, open_browser=False) as page:
        for each in (simulation, Simulation(sketch, THINGS, seed=1)):
            with page.watch(each):
                each.connect()
                each.enable()
                move(each, sketch.home + 0.1, 0, ticks=30)
    assert capsys.readouterr().out == ""


def test_the_table_has_the_height_that_everything_assumes(simulation: Simulation) -> None:
    table = simulation.model.geom("table")
    assert table.pos[2] + table.size[2] == pytest.approx(0)
    assert simulation.model.opt.timestep * 4 == pytest.approx(0.02)
    assert mujoco.mj_id2name(simulation.model, mujoco.mjtObj.mjOBJ_CAMERA, 0) == "camera/front"
