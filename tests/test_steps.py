"""The longer steps of the SDK: put something down, push it, press it, and draw."""

import math
from collections.abc import Callable, Iterator
from dataclasses import replace
from typing import Any

import numpy as np
import pytest

from ropaca import library, protocol
from ropaca.objects import Colour, Shape
from ropaca.protocol import Pose, Refused, SceneObject, Target, sized
from ropaca.runtime.run import planner_for
from ropaca.runtime.story import where_things_are
from ropaca.types import RobotState
from test_session import Bench

PEN = SceneObject(
    name="blue pen", colour="blue", shape="pen", position=(0, 0, 0), size=(0.008, 0.008, 0.04)
)
SQUARE = ((0.2, -0.03), (0.26, -0.03), (0.26, 0.03), (0.2, 0.03), (0.2, -0.03))


def thing(shape: Shape, colour: Colour, x: float, y: float, turn: float = 0) -> SceneObject:
    size = sized(shape, 0.035 if shape == "button" else 0.025)
    place = (x, y, size[2] / 2)
    return SceneObject(
        name=f"{colour} {shape}", colour=colour, shape=shape, position=place, size=size, turn=turn
    )


type Table = Callable[..., Bench]


@pytest.fixture(params=["so101", "wx250s"])
def table(request: pytest.FixtureRequest) -> Iterator[Table]:
    """One hand with a finger that can't move, and one with two that can."""
    benches: list[Bench] = []
    robot = library.arm(request.param)
    planner = planner_for(robot, library.skill("pick-cube")[1])

    def lay(*things: SceneObject) -> Bench:
        benches.append(Bench(robot, things, planner))
        return benches[-1]

    yield lay
    for bench in benches:
        bench.safety.disconnect()


def find(bench: Bench, what: str) -> Target:
    (target,) = bench.ask(protocol.Find(description=what))
    assert isinstance(target, Target)
    return target


def place(bench: Bench, name: str) -> tuple[float, float, float]:
    x, y, z = bench.simulation.truth()[name].position
    return x, y, z


def refused(bench: Bench, request: protocol.Request[Any]) -> Refused:
    with pytest.raises(Refused) as caught:
        bench.ask(request)
    return caught.value


def test_put_down(table: Table) -> None:
    bench = table(thing("cube", "red", 0.22, 0.06, turn=0.3))
    bench.pick("red cube")
    bench.ask(protocol.PutDown(x=0.2, y=-0.08, speed=0.5))
    x, y, z = place(bench, "red cube")
    assert math.dist((x, y), (0.2, -0.08)) < 0.006
    assert z == pytest.approx(0.0125, abs=0.001)
    assert bench.said[-1] == "Put it down 22 cm from the arm."
    assert not bench.ask(protocol.IsHolding())
    # Now it is somewhere else, so there is nothing left to put down.
    assert refused(bench, protocol.PutDown(x=0.2, y=0, speed=0.5)).code == "grasp_missed"


def test_stack(table: Table) -> None:
    bench = table(thing("cube", "red", 0.22, 0.06), thing("cube", "blue", 0.2, -0.06, turn=0.5))
    below = find(bench, "blue cube")
    bench.pick("red cube")
    x, y, z = below.position
    bench.ask(protocol.PutDown(x=x, y=y, height=z + below.size[2] / 2, speed=0.5))
    assert math.dist(place(bench, "red cube"), (x, y, z + 0.025)) < 0.006
    assert math.dist(place(bench, "blue cube"), (x, y, z)) < 0.003


def test_in_a_crowd_the_hand_opens_only_a_little() -> None:
    """Wide open, a Gen3 lite's fingers hit a cube that is 6 cm away, on both sides of the hand."""
    robot = library.arm("gen3lite")
    colours: tuple[Colour, ...] = ("blue", "green", "orange", "purple")
    ways = [math.radians(45 * number) for number in range(4)]
    others = [
        thing("cube", colour, 0.23 + 0.06 * math.cos(way), 0.06 * math.sin(way))
        for colour, way in zip(colours, ways, strict=True)
    ]
    planner = planner_for(robot, library.skill("pick-cube")[1])
    bench = Bench(robot, [thing("cube", "red", 0.2, 0.14), *others], planner)
    for to in ((0.23, 0), (0.2, -0.14)):  # in among them, and out again
        for each in others:
            find(bench, each.name)
        bench.pick("red cube")
        bench.ask(protocol.PutDown(x=to[0], y=to[1], speed=1))
        assert math.dist(place(bench, "red cube")[:2], to) < 0.006
        for each in others:
            assert math.dist(place(bench, each.name), each.position) < 0.001
    bench.safety.disconnect()


def test_it_notices_that_it_has_dropped_it(table: Table) -> None:
    bench = table(thing("cube", "red", 0.22, 0.06))
    bench.pick("red cube")
    joint = bench.simulation.model.joint("object/red cube").qposadr[0]
    bench.simulation.data.qpos[joint : joint + 2] += 0.1  # someone takes it away
    assert refused(bench, protocol.PutDown(x=0.2, y=-0.08, speed=0.5)).code == "dropped"


@pytest.mark.parametrize("to", [(0.26, -0.02), (0.2, -0.09)])
def test_push(table: Table, to: tuple[float, float]) -> None:
    bench = table(thing("cube", "red", 0.21, 0.04, turn=0.4))
    bench.ask(protocol.Push(target=find(bench, "red cube"), x=to[0], y=to[1], speed=0.3))
    x, y, z = place(bench, "red cube")
    assert math.dist((x, y), to) < 0.01
    assert z == pytest.approx(0.0125, abs=0.001)


def test_press(table: Table) -> None:
    bench = table(thing("button", "red", 0.22, 0.06), thing("button", "blue", 0.22, -0.06))
    for colour in ("blue", "red", "blue"):
        button = find(bench, f"{colour} button")
        bench.ask(protocol.Press(target=button, depth=0.005, speed=0.3))
    assert bench.simulation.pressed == ["blue button", "red button", "blue button"]
    why = refused(bench, protocol.PlanGrasp(target=find(bench, "red button")))
    assert "can't be picked up" in str(why)


def test_draw(table: Table) -> None:
    bench = table(PEN)
    bench.ask(protocol.Draw(points=SQUARE, pen=0.04, speed=0.3))
    drawn = bench.simulation.drawn
    for x, y in SQUARE:
        assert min(math.dist((x, y), dot) for dot in drawn) < 0.003
    # Every dot is on one of the four sides.
    assert max(abs(max(abs(x - 0.23), abs(y)) - 0.03) for x, y in drawn) < 0.003
    # With the pen in the air there is no line.
    bench.ask(protocol.GoHome(speed=1))
    assert bench.simulation.drawn == drawn


def test_draw_a_circle_with_an_arm_that_hangs_down(table: Table) -> None:
    """The WidowX leaves gaps in it if it doesn't slow down."""
    bench, turns = table(PEN), np.linspace(0, 2 * math.pi, 37)
    circle = np.stack([0.23 + 0.035 * np.cos(turns), 0.035 * np.sin(turns)], axis=1)
    bench.ask(protocol.Draw(points=tuple(map(tuple, circle)), pen=0.04, speed=0.3))
    drawn = np.array(bench.simulation.drawn)
    assert abs(np.linalg.norm(drawn - (0.23, 0), axis=1) - 0.035).max() < 0.003
    assert max(np.linalg.norm(drawn - point, axis=1).min() for point in circle) < 0.003
    assert bench.said == ["Moved the pen along a line of 22 cm."]  # and nothing to complain about


@pytest.mark.parametrize(
    ("lie", "sentence"),
    [
        ({"estimated": True}, "This arm can't say where it is, so nobody knows how exact"),
        ({}, "This arm couldn't stay on the line. The pen was up to"),
    ],
)
def test_draw_with_an_arm_that_nobody_can_be_sure_of(
    table: Table, monkeypatch: pytest.MonkeyPatch, lie: dict[str, Any], sentence: str
) -> None:
    bench = table(PEN)
    read = bench.simulation.read

    def says() -> RobotState:
        # Its second joint is always 2 degrees away from wherever it is told to be.
        away = np.radians(2) * (np.arange(len(bench.controller.sent.joints)) == 1)
        return replace(read(), joints=bench.controller.sent.joints + away, **lie)

    monkeypatch.setattr(bench.simulation, "read", says)
    bench.ask(protocol.Draw(points=SQUARE[:2], pen=0.04, speed=0.3))
    assert bench.said[0].startswith(sentence)


def test_a_full_hand_does_not_push_or_press(table: Table) -> None:
    bench = table(thing("cube", "red", 0.22, 0.06), thing("cube", "blue", 0.2, -0.06))
    other = find(bench, "blue cube")
    bench.pick("red cube")
    for request in (
        protocol.Push(target=other, x=0.25, y=-0.06, speed=0.3),
        protocol.Press(target=other, depth=0.005, speed=0.3),
    ):
        assert refused(bench, request).code == "collision_risk"


def test_the_log_says_where_things_ended_up() -> None:
    before = [thing("cube", "red", 0.2, 0.1), thing("cube", "blue", 0.2, -0.1), PEN]
    now = {
        "red cube": Pose(position=(0.251, -0.04, 0.0125)),
        "blue cube": Pose(position=(0.201, -0.1, 0.0125)),
    }
    assert where_things_are(before, now) == (
        "The red cube went from x 200, y 100 to x 251, y -40, z 12 mm. "
        "The blue cube is still at x 201, y -100 mm."
    )
    assert where_things_are([PEN], {}) == ""


def test_it_can_always_go_back_up_where_it_came_down() -> None:
    """This near to its base, a Panda finds no way up from there, except the one that it took."""
    robot = library.arm("panda")
    planner = planner_for(robot, library.skill("pick-cube")[1])
    bench = Bench(robot, [thing("cube", "red", 0.14, -0.13)], planner)
    target = Target(
        colour="red", shape="cube", position=(0.14, -0.13, 0.0125), size=(0.025, 0.025, 0.025)
    )
    bench.ask(protocol.SetGripper(opening=1))
    pose = bench.ask(protocol.PlanGrasp(target=target)).pose
    bench.ask(protocol.Move(pose=pose, above=protocol.HOVER, speed=0.5))
    bench.ask(protocol.Move(pose=pose, straight=True, speed=0.5))
    bench.ask(protocol.SetGripper(opening=0))
    x, y, z = bench.ask(protocol.WhereIsTool()).position
    bench.ask(protocol.Move(pose=Pose(position=(x, y, z + 0.06)), straight=True, speed=0.5))
    now = bench.ask(protocol.WhereIsTool()).position
    assert math.dist(now, (x, y, z + 0.06)) < 0.003
    bench.safety.disconnect()


def test_the_hand_does_not_come_down_on_its_way() -> None:
    """Straight from one of these postures to the other, a Panda swings its elbow, and its hand
    nearly touches the table."""
    robot = library.arm("panda")
    planner = planner_for(robot, library.skill("pick-cube")[1])
    here = np.array([-1.795, -0.822, 1.663, -2.966, 1.498, 2.322, 2.133])
    there = np.array([-2.369, -0.043, 2.897, -2.887, 2.897, 3.336, 2.886])
    bench = Bench(robot, [], planner)
    bench.session._go([[robot.home, here]], 1)
    heights: list[float] = []
    bench.simulation.after_tick = lambda: heights.append(
        planner.kinematics.tool(bench.simulation.read().joints).position[2]
    )
    pose = planner.kinematics.tool(there)
    bench.session._go(bench.session._ways(there), 1)
    assert (
        math.dist(planner.kinematics.tool(bench.controller.sent.joints).position, pose.position)
        < 0.001
    )
    assert min(heights) > 0.05
    bench.safety.disconnect()


def test_it_takes_a_detour_if_it_has_to() -> None:
    """Folded over backwards like this, a Gen3 lite can't go straight home."""
    robot = library.arm("gen3lite")
    planner = planner_for(robot, library.skill("pick-cube")[1])
    here, home = np.array([2.37, 0.26, -2.12, -1.57, 0.76, -1.13]), np.array(robot.home)
    assert any(planner.obstacle(joints, 1) for joints in np.linspace(here, home, 200))
    _, around, _ = next(planner.detours(here, home, 1))
    for before, after in ((here, around), (around, home)):
        assert not any(planner.obstacle(joints, 1) for joints in np.linspace(before, after, 200))
