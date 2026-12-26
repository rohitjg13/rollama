"""Where the hand goes to hold something."""

import math
from pathlib import Path

import numpy as np
import pytest

from rollama import frames
from rollama.kinematics import Kinematics
from rollama.objects import Shape
from rollama.protocol import HOVER, Pose, Refused, Target
from rollama.robot import Robot
from rollama.runtime.planner import GAP, SPARE, TILT, Planner
from rollama.types import Array
from test_robot import copy


def planner(robot: Robot) -> Planner:
    return Planner(robot, Kinematics(robot), lambda joints, gripper: None)


def thing(
    shape: Shape = "cube", at: tuple[float, float] = (0.18, 0.04), turn: float = 0.3
) -> Target:
    size = {"cube": (0.025, 0.025, 0.025), "block": (0.05, 0.025, 0.02), "ball": (0.03,) * 3}[shape]
    return Target(colour="red", shape=shape, position=(*at, size[2] / 2), size=size, turn=turn)


def fingers(grasp: Pose) -> Array:
    """The direction in which the fingers close."""
    assert grasp.rotation is not None
    return frames.matrix(grasp.rotation)[:, 1]


@pytest.mark.parametrize("turn", [-2.5, -0.8, 0, 0.3, 1.5])
def test_a_cube_is_held_by_two_opposite_sides(sketch: Robot, turn: float) -> None:
    grasp = planner(sketch).grasp(thing(turn=turn), HOVER, sketch.home).pose
    assert grasp.position == pytest.approx((0.18, 0.04, SPARE))
    across = fingers(grasp)
    angle = math.atan2(across[1], across[0]) - turn
    assert math.sin(2 * angle) == pytest.approx(0, abs=1e-6)  # square to one of its sides


@pytest.mark.parametrize("turn", [-2.5, -0.8, 0, 0.3, 1.5])
def test_a_block_is_never_held_by_its_ends(sketch: Robot, turn: float) -> None:
    grasp = planner(sketch).grasp(thing("block", turn=turn), HOVER, sketch.home).pose
    assert fingers(grasp) @ [math.cos(turn), math.sin(turn), 0] == pytest.approx(0, abs=1e-6)


def test_the_finger_that_cannot_move_goes_beside_it(tmp_path: Path) -> None:
    robot = Robot.load(copy(tmp_path, ("type: parallel", "type: pivot")))
    x, y, _ = planner(robot).grasp(thing("ball"), HOVER, robot.home).pose.position
    assert math.dist((x, y), (0.18, 0.04)) == pytest.approx(0.030 / 2 + GAP)


def test_there_is_room_for_a_finger_that_dips_while_it_closes(sketch: Robot) -> None:
    kinematics = Kinematics(sketch)

    def obstacle(joints: Array, gripper: float) -> str | None:
        """A finger that swings, and hangs 8 mm lower halfway than it does open or closed."""
        dips = 0.008 * math.sin(math.pi * gripper)
        return "a finger is in the table" if kinematics.tool(joints).position[2] < dips else None

    plans = Planner(sketch, Kinematics(sketch), obstacle)
    pose = plans.grasp(thing(), HOVER, sketch.home).pose
    assert pose.position[2] == pytest.approx(0.008 + SPARE, abs=1.1e-3)
    there = plans.way_down(pose, HOVER, sketch.home, 1)[-1]
    assert plans.free_to_move(there, 1, 0) is None


def test_a_thing_that_is_too_wide(sketch: Robot) -> None:
    box = Target(colour="red", shape="cube", position=(0.18, 0, 0.04), size=(0.08,) * 3)
    with pytest.raises(Refused, match=r"80 mm wide, and this gripper only opens 60 mm") as caught:
        planner(sketch).grasp(box, HOVER, sketch.home)
    assert caught.value.code == "grasp_missed"


def test_the_hand_comes_straight_down(sketch: Robot) -> None:
    plans = planner(sketch)
    pose = plans.grasp(thing(), HOVER, sketch.home).pose
    way = [plans.kinematics.tool(joints) for joints in plans.way_down(pose, HOVER, sketch.home, 1)]
    places = np.array([tool.position for tool in way])
    assert places[0] == pytest.approx([0.18, 0.04, SPARE + HOVER], abs=1e-3)
    assert places[-1] == pytest.approx([0.18, 0.04, SPARE], abs=1e-3)
    assert np.abs(places[:, :2] - [0.18, 0.04]).max() < 0.002
    assert (np.diff(places[:, 2]) < 0).all()
    assert way[-1].rotation is not None
    down = frames.matrix(way[-1].rotation)[:, 2] @ [0, 0, -1]
    assert math.acos(min(1, float(down))) <= TILT + 1e-3


@pytest.mark.parametrize("place", [(0.6, 0, 0.1), (0.18, 0, -0.3)])
def test_a_place_it_cannot_get_to(sketch: Robot, place: tuple[float, float, float]) -> None:
    with pytest.raises(Refused) as caught:
        planner(sketch).reach(Pose(position=place), sketch.home, gripper=1)
    assert caught.value.code == "out_of_reach"


def test_no_posture_in_which_it_would_hit_something(sketch: Robot) -> None:
    plans = Planner(sketch, Kinematics(sketch), lambda joints, gripper: "the hand is in the way")
    with pytest.raises(Refused):
        plans.reach(Pose(position=(0.18, 0, 0.1)), sketch.home, gripper=1)
