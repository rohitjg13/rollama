"""Where the hand goes to hold something."""

import math
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from ropaca import frames
from ropaca.kinematics import Kinematics
from ropaca.objects import Shape
from ropaca.protocol import HOVER, Pose, Refused, Target
from ropaca.robot import Robot
from ropaca.runtime.planner import GAP, SPARE, TILT, Planner
from ropaca.types import Array
from test_kinematics import ARMS, build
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


def blocked_below(robot: Robot, height: float, up_to: float = math.inf) -> Planner:
    """For an arm whose hand can't get lower than this, up to some distance from its base."""
    kinematics = Kinematics(robot)

    def obstacle(joints: Array, gripper: float) -> str | None:
        x, y, z = kinematics.tool(joints).position
        return "the hand is in the way" if z < height and math.hypot(x, y) < up_to else None

    return Planner(robot, kinematics, obstacle)


def test_an_awkward_place_does_not_decide_how_low_the_hand_can_go(sketch: Robot) -> None:
    assert blocked_below(sketch, 0.02).lowest == pytest.approx(0.02 + SPARE, abs=1.1e-3)
    assert blocked_below(sketch, 0.02, up_to=0.12).lowest == pytest.approx(SPARE)


def test_an_arm_that_can_only_point_down_close_to_the_table(sketch: Robot) -> None:
    kinematics = Kinematics(sketch)

    def obstacle(joints: Array, gripper: float) -> str | None:
        return None if 0.02 < kinematics.tool(joints).position[2] < 0.08 else "something else"

    lowest = Planner(sketch, kinematics, obstacle).lowest
    assert lowest == pytest.approx(0.02 + SPARE, abs=1.1e-3)


def test_a_hand_that_cannot_get_down_to_a_thing(sketch: Robot) -> None:
    with pytest.raises(Refused, match=r"lower than 33 mm .* red cube is only 25 mm") as caught:
        blocked_below(sketch, 0.0295).grasp(thing(), HOVER, sketch.home)
    assert caught.value.code == "out_of_reach"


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


@pytest.fixture
def twisty(tmp_path: Path) -> Robot:
    """An arm whose forearm, joint 3, can turn over while the hand stays in the same place."""
    turns = [(old, new.replace("90, 90]", "200, 200]")) for old, new in ARMS["six joints"]]
    return build(tmp_path, *[(old, new.replace('"-90 90"', '"-200 200"')) for old, new in turns])


PLACE = Pose(position=(0.18, 0.04, 0.005), rotation=frames.pointing_down(0.3))


def test_another_posture_if_there_is_no_way_up_from_the_first(twisty: Robot) -> None:
    seen, past = Kinematics(twisty), 0.3

    def obstacle(joints: Array, gripper: float) -> str | None:
        """Above the table is something that the forearm only gets past if it is turned over."""
        blocked = seen.tool(joints).position[2] > 0.02 and abs(joints[3]) < past
        return "the forearm would hit it" if blocked else None

    plans = Planner(twisty, Kinematics(twisty), obstacle)
    assert abs(plans.reach(PLACE, twisty.home, 1)[3]) < past  # the first one that it finds
    way = plans.way_down(PLACE, HOVER, twisty.home, 1)
    assert min(abs(joints[3]) for joints in way) >= past
    assert plans.kinematics.tool(way[-1]).position == pytest.approx(PLACE.position, abs=1e-3)

    past = 9  # further than any joint turns, so now there is no way at all
    with pytest.raises(Refused, match="can't come down on it from above"):
        plans.way_down(PLACE, HOVER, twisty.home, 1)


def test_a_way_without_large_swings_if_there_is_one(
    twisty: Robot, monkeypatch: pytest.MonkeyPatch
) -> None:
    plans = planner(twisty)
    line, swinging = plans.kinematics.line, {"over": 0.0, "not over": 1.0}

    def with_a_swing(start: Array, *rest: Any, **more: Any) -> list[Array]:
        swing = swinging["over" if abs(start[3]) > 2 else "not over"]
        way = line(start, *rest, **more)
        return [*way, way[-1] + swing]

    monkeypatch.setattr(plans.kinematics, "line", with_a_swing)
    assert abs(plans.way_down(PLACE, HOVER, twisty.home, 1)[-1][3]) > 2
    swinging["over"] = 2.0  # now both swing, and the first one less
    assert abs(plans.way_down(PLACE, HOVER, twisty.home, 1)[-1][3]) < 2


@pytest.mark.parametrize("place", [(0.6, 0, 0.1), (0.18, 0, -0.3)])
def test_a_place_it_cannot_get_to(sketch: Robot, place: tuple[float, float, float]) -> None:
    with pytest.raises(Refused) as caught:
        planner(sketch).reach(Pose(position=place), sketch.home, gripper=1)
    assert caught.value.code == "out_of_reach"


def test_no_posture_in_which_it_would_hit_something(sketch: Robot) -> None:
    plans = Planner(sketch, Kinematics(sketch), lambda joints, gripper: "the hand is in the way")
    with pytest.raises(Refused):
        plans.reach(Pose(position=(0.18, 0, 0.1)), sketch.home, gripper=1)
