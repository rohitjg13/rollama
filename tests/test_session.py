"""What the runtime answers a skill, with a simulated arm that does what it is told."""

import threading
from collections.abc import Callable, Iterator, Sequence
from types import SimpleNamespace
from typing import Any, cast

import numpy as np
import pytest

from ropaca import library, protocol
from ropaca.kinematics import Kinematics
from ropaca.protocol import Pose, Refused, SceneObject
from ropaca.robot import Robot
from ropaca.runtime.controller import Controller
from ropaca.runtime.planner import Planner
from ropaca.runtime.session import Session
from ropaca.safety import SafetyLayer
from ropaca.sim import Simulation
from ropaca.types import Array, Camera, Lens, View

THINGS = (
    SceneObject(
        name="a", colour="red", shape="cube", position=(0.18, 0.05, 0.0125), size=(0.025,) * 3
    ),
    SceneObject(
        name="b", colour="blue", shape="cube", position=(0.18, -0.08, 0.0125), size=(0.025,) * 3
    ),
)


class OldCamera:
    def take(self) -> View:
        picture = np.zeros((4, 4, 3), np.uint8)
        return View(picture, -2.0, Lens(4, 4, 4, 4, 2, 2), np.zeros(3), np.eye(3))


class LooseCamera:
    def take(self) -> View:
        raise OSError("Camera 0 has stopped sending pictures.")


class Bench:
    """A session, and what goes on around it."""

    def __init__(
        self, robot: Robot, things: Sequence[SceneObject] = THINGS, planner: Planner | None = None
    ) -> None:
        self.said: list[str] = []
        self.blocked: Callable[[Array], str | None] = lambda joints: None
        self.simulation = Simulation(robot, things)
        self.safety = SafetyLayer(self.simulation, robot)
        self.safety.connect()
        self.safety.enable()
        planner = planner or Planner(
            robot, Kinematics(robot), lambda joints, _: self.blocked(joints)
        )
        self.controller = Controller(
            self.safety,
            live=False,
            limit=60,
            stop=threading.Event(),
            on_tick=lambda state, sent: None,
        )
        cameras: dict[str, Camera] = {"old": OldCamera(), "loose": LooseCamera()}
        self.session = Session(
            planner,
            self.controller,
            cameras,
            library.skill("pick-cube")[1],
            {"object": "red cube"},
            speed=1,
            share=lambda image: image.shape,
            say=self.said.append,
            simulation=self.simulation,
            true_positions=True,
        )

    def ask(self, request: protocol.Request[Any]) -> Any:
        return self.session.handle(request)

    def pick(self, what: str) -> None:
        (target,) = self.ask(protocol.Find(description=what))
        grasp = self.ask(protocol.PlanGrasp(target=target))
        pose, opening = grasp.pose, grasp.opening
        self.ask(protocol.SetGripper(opening=1))
        self.ask(protocol.Move(pose=pose, above=protocol.HOVER, opening=opening, speed=1))
        self.ask(protocol.Move(pose=pose, opening=opening, speed=0.5, straight=True))
        self.ask(protocol.SetGripper(opening=0))
        self.ask(protocol.Move(pose=pose.moved(z=0.06), speed=1, straight=True))


@pytest.fixture
def bench(sketch: Robot) -> Iterator[Bench]:
    bench = Bench(sketch)
    yield bench
    bench.safety.disconnect()


def test_a_whole_pick(bench: Bench) -> None:
    bench.pick("red cube")
    assert bench.ask(protocol.IsHolding()) is True
    result = bench.ask(protocol.CheckSuccess())
    assert result.success, result.message
    assert bench.said == [
        "Saw a red cube, 19 cm from the arm.",
        "Opened the gripper.",
        "Moved above it.",
        "Moved 6 cm straight down.",
        "Closed the gripper.",
        "Moved 6 cm straight up.",
        "Felt that it is holding something.",
    ]


def test_only_the_first_answer_counts(bench: Bench) -> None:
    """Or a skill could try until the simulation says that it worked, which no real arm does."""
    first = bench.ask(protocol.CheckSuccess())
    assert (first.success, first.code) == (False, "grasp_missed")
    bench.pick("red cube")
    assert bench.ask(protocol.CheckSuccess()) == first


def test_the_time(bench: Bench) -> None:
    """Without it, a skill can't keep to a beat: it doesn't know how long a movement took."""
    before = bench.ask(protocol.WhatTime())
    assert before < 0.1
    bench.ask(protocol.Wait(seconds=1.5))
    assert bench.ask(protocol.WhatTime()) - before == pytest.approx(1.5, abs=0.05)
    bench.pick("red cube")
    assert bench.ask(protocol.WhatTime()) == pytest.approx(bench.simulation.data.time, abs=0.05)


def test_something_that_was_dropped(bench: Bench) -> None:
    bench.pick("red cube")
    bench.ask(protocol.SetGripper(opening=1))
    assert bench.ask(protocol.CheckSuccess()).code == "dropped"


def test_lifting_the_wrong_thing_is_no_success(bench: Bench) -> None:
    bench.pick("blue cube")
    bench.ask(protocol.Find(description="red cube"))
    result = bench.ask(protocol.CheckSuccess())
    assert not result.success
    assert result.message == "The red cube is still on the table."


@pytest.mark.parametrize(
    ("request_", "code", "why"),
    [
        (protocol.Find(description="red sock"), "object_not_found", "sock"),
        (protocol.TakeImage(camera="wrist"), "hardware_fault", "This arm has: old, loose."),
        (protocol.TakeImage(camera="loose"), "hardware_fault", "stopped sending pictures"),
        (protocol.TakeImage(camera="old"), "hardware_fault", "seconds old"),
        (protocol.FindSpot(shape="cube", size=(0.02,) * 3), "hardware_fault", "FindSpot"),
        (protocol.Move(pose=Pose(position=(2, 0, 0.1)), speed=1), "out_of_reach", "too far away"),
    ],
)
def test_what_it_cannot_do(
    bench: Bench, request_: protocol.Request[Any], code: str, why: str
) -> None:
    with pytest.raises(Refused, match=why) as caught:
        bench.ask(request_)
    assert caught.value.code == code
    assert bench.said == [str(caught.value)]


def test_the_arm_goes_round_what_is_in_its_way(bench: Bench, sketch: Robot) -> None:
    left, right = Pose(position=(0.14, 0.14, 0.12)), Pose(position=(0.14, -0.14, 0.12))
    bench.ask(protocol.Move(pose=left, speed=1))
    # The straight way there passes the middle with the arm stretched out, and that is blocked.
    seen = []

    def blocked(joints: Array) -> str | None:
        seen.append(joints)
        in_the_middle = abs(joints[0]) < 0.3
        folded = np.abs(joints[1:] - sketch.home[1:]).max() < 0.2
        return "the hand would touch a post" if in_the_middle and not folded else None

    bench.blocked = blocked
    bench.ask(protocol.Move(pose=right, speed=1))
    x, y, _ = bench.ask(protocol.WhereIsTool()).position
    assert (x, y) == pytest.approx((0.14, -0.14), abs=0.003)
    assert seen


def test_it_says_what_is_in_the_way(bench: Bench) -> None:
    pose = Pose(position=(0.14, 0.14, 0.12))
    bench.ask(protocol.Move(pose=pose, speed=1))
    bench.blocked = lambda joints: "the hand would touch a post" if joints[0] < 0.5 else None
    before = bench.controller.state.time
    with pytest.raises(Refused, match="because the hand would touch a post") as caught:
        bench.ask(protocol.GoHome(speed=1))
    assert caught.value.code == "collision_risk"
    assert bench.controller.state.time - before < 0.1  # it never set off


def test_a_skill_sees_through_the_camera(bench: Bench) -> None:
    """And isn't told where things are, which the simulation knows. Its numbers depend on that."""
    session = cast(Any, bench.session)
    session._true_positions, session._cameras = False, {"front": OldCamera()}
    with pytest.raises(Refused, match="The front camera's last picture is"):
        bench.ask(protocol.Find(description="red cube"))


def test_an_arm_that_cannot_feel_says_so(bench: Bench) -> None:
    session = cast(Any, bench.session)
    session._simulation = None  # a real arm, where nobody can look up the truth
    session._controller = SimpleNamespace(
        wait=lambda seconds: None,
        state=SimpleNamespace(estimated=True, gripper=0.5, joints=bench.controller.state.joints),
        sent=SimpleNamespace(gripper=0.0),
    )
    assert bench.ask(protocol.IsHolding()) is None
    result = bench.ask(protocol.CheckSuccess())
    assert result.success is None
    assert result.message == "Look at it. It worked if the arm holds the red cube up."
