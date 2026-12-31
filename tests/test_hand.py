"""Learned skills that know no joints, but only the hand. Their policies only pretend here.

Three arms: the SO-101, on which only one finger moves, the Panda with a joint to spare, and the
Gen3 lite, which no such skill in here has learned on.
"""

import json
import math
import re
import threading
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import cast

import numpy as np
import pytest
from pydantic import ValidationError
from typer.testing import CliRunner

from conftest import changed_skill
from policies import TESTED, hand_skill, pretend
from ropaca import adapter, learned, library, matcher, own, recorder
from ropaca.cli import app, real
from ropaca.matcher import Check, Level, Trials
from ropaca.perception import standard
from ropaca.recorder import Run
from ropaca.robot import Robot
from ropaca.runtime import controller
from ropaca.runtime.controller import Controller
from ropaca.runtime.hand import SAME, Hand
from ropaca.runtime.run import SETTLING, Options, perform, planner_for, simulate
from ropaca.safety import Obstacles
from ropaca.schemas import LearnedSkill
from ropaca.schemas.skill import Action, Area
from ropaca.types import TICK, Array, JointTargets, RobotState, View, now
from servos import ServoArm

pytestmark = pytest.mark.usefixtures("home")

ARMS = ("so101", "panda", "gen3lite")
AREA = Area(x_mm=(60, 440), y_mm=(-320, 320))
HOLD = "return (tuple(state),)"
RATE = 10


@pytest.fixture(params=ARMS)
def robot(request: pytest.FixtureRequest) -> Robot:
    return library.arm(request.param)


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    return hand_skill(tmp_path / "skill", library.arm("so101"))


def loaded(folder: Path, *changes: tuple[str, str]) -> LearnedSkill:
    file = folder / "skill.yaml"
    text = file.read_text()
    for old, new in changes:
        assert old in text
        text = text.replace(old, new)
    file.write_text(text)
    skill = library.skill(str(folder))[1]
    assert isinstance(skill, LearnedSkill)
    return skill


# --- The numbers of the hand ---


def test_joint_angles_become_the_hand_and_the_other_way_round(robot: Robot) -> None:
    """All around, and with every turn. The wrist never gets to its end, where the hand would have
    to lean, and an arm with a joint to spare doesn't fold up."""
    hand, free, posture = Hand(robot), Obstacles(robot), robot.home
    for step in range(200):
        way, turn = 0.6 * math.sin(step / 15), step * math.radians(3)
        place = (0.24 * math.cos(way), 0.24 * math.sin(way), 0.06 + 0.04 * math.cos(step / 7))
        wanted = (*place, math.cos(SAME * turn), math.sin(SAME * turn), 0.5)
        posture = hand.joints(wanted, posture)
        assert hand.missing(wanted, posture) < 0.001
        *there, c, s, gripper = hand.numbers(posture, 0.5)
        assert (*there, gripper) == pytest.approx((*place, 0.5), abs=0.001)
        off = math.remainder(math.atan2(s, c) - SAME * turn, math.tau) / SAME
        assert abs(off) < math.radians(5)
        assert free(posture, 0.5) is None


def test_a_hand_that_is_told_to_go_too_low_can_still_close(robot: Robot) -> None:
    """On the SO-101, the finger dips lower on its way. The safety layer then held the arm above the
    table, and a network that saw nothing change asked for the same until its time was up."""
    hand, free, posture = Hand(robot), Obstacles(robot), robot.home
    for turn in np.radians(range(-40, 41, 20)):
        told = (by_hand_x(robot), 0.03, 0.0, math.cos(SAME * turn), math.sin(SAME * turn), 1)
        for _ in range(5):
            posture = hand.joints(told, posture)
        assert [free(posture, opening) for opening in np.linspace(0, 1, 21)] == [None] * 21


def test_the_middle_is_beside_a_finger_that_never_moves() -> None:
    """On the SO-101 a cube lies at one finger, and not in the middle of the open hand."""
    so101, panda = library.arm("so101"), library.arm("panda")
    for each, off in ((so101, 0.0245), (panda, 0)):
        tool = planner_for(each, None).kinematics.tool(each.home).position
        assert Hand(each).missing(tool, each.home) == pytest.approx(off, abs=1e-6)


@pytest.mark.parametrize("speed", [1, 0.25])
def test_far_and_impossible_places_become_slow_steps_and_are_counted(
    robot: Robot, speed: float
) -> None:
    by_hand = adapter.ByHand(robot, RATE * speed, speed)
    here = by_hand.state(JointTargets(robot.home, 0))
    places = [(9.0, 0, -9), (1e200, -1e200, 0.1), (-0.2, 0, 0.1), (0.2, -0.2, 0.1), here[:3]]
    actions = [(*place, 0, 0, 7) for place in places for _ in range(3)]
    way = list(by_hand.way(actions, JointTargets(robot.home, 0)))
    slower = 2 if robot.profile.model == "gen3lite" else 1  # it may only move half as fast
    assert len(way) == round(len(actions) / RATE / speed / TICK) * slower
    joints = np.array([robot.home, *(each.joints for each in way)])
    assert np.isfinite(joints).all()
    assert (abs(np.diff(joints, axis=0)) <= robot.max_speed * speed * TICK * 1.001).all()
    assert max(each.gripper for each in way) == pytest.approx(1)
    assert by_hand.too_fast > 3
    assert by_hand.too_far >= 6  # and not those that it can reach
    assert by_hand.too_far <= 9


def test_an_arm_that_hangs_down_gets_to_where_it_was_told(robot: Robot) -> None:
    """What is missing is added after every look, and never more than an arm may hang."""
    by_hand, hangs = adapter.ByHand(robot, RATE, 1), np.zeros(len(robot.home))
    place, off = [*by_hand.state(JointTargets(robot.home, 0))[:5], 0.0], []

    class Hanging:
        def __init__(self) -> None:
            self.sent = JointTargets(robot.home, 0)
            self.state = RobotState(0, robot.home, 0)

        def steer(self, step: Callable[[JointTargets], JointTargets], more: object) -> None:
            for _ in range(round(1 / RATE / TICK) * 10 * 2):
                self.sent = step(self.sent)
            self.state = RobotState(0, self.sent.joints - hangs, 0)

    arm = Hanging()
    for sag, most in ((0.05, 0.001), (1.0, 1.0)):
        hangs[1] = sag
        for _ in range(12):
            by_hand.steer(cast(Controller, arm), [place] * 10)
        assert by_hand._last is not None
        off.append(float(arm.sent.joints[1] - by_hand._last[1]))
        assert abs(arm.state.joints[1] - by_hand._last[1]) < most
    assert off == pytest.approx([0.05, math.radians(9)], abs=0.002)


def test_an_arm_that_is_only_late_is_not_corrected(robot: Robot) -> None:
    """While it moves, every servo is a little behind. Taken for hanging, that would push the hand
    past its place, and it would stay there for seconds."""
    by_hand, x = adapter.ByHand(robot, RATE, 1), by_hand_x(robot)

    class Late:
        def __init__(self) -> None:
            self.sent = JointTargets(robot.home, 0)
            self.were = [robot.home] * 6  # a tenth of a second
            self.state = RobotState(0, robot.home, 0)

        def steer(self, step: Callable[[JointTargets], JointTargets], more: object) -> None:
            for _ in range(round(1 / RATE / TICK) * 10):
                self.sent = step(self.sent)
                self.were = [*self.were[1:], self.sent.joints]
            self.state = RobotState(0, self.were[0], 0)

    arm = Late()
    for look in range(6):
        way = [(x, 0.02 * (look + part / 10), 0.12, 1, 0, 0.0) for part in range(1, 11)]
        by_hand.steer(cast(Controller, arm), way)
    assert abs(by_hand._hangs).max() < 1e-6


def by_hand_x(robot: Robot) -> float:
    """A place ahead that all these arms reach with ease."""
    return min(0.24, robot.profile.limits.workspace[1][0] / 2)


def test_the_place_stays_with_a_cube_that_a_finger_pushes(robot: Robot) -> None:
    """For a skill that also puts things down. On the SO-101 the closing finger pushes a cube to the
    other one, 12 mm away. Two fingers that close alike push it nowhere."""
    plain, follows = Hand(robot), Hand(robot, follows=True)
    opening = robot.profile.gripper.max_opening
    around_it = 0.025 / opening
    here = np.array(plain.numbers(robot.home, 1))
    assert follows.numbers(robot.home, 1) == pytest.approx(here)
    moved = np.array(follows.numbers(robot.home, around_it))[:3] - here[:3]
    pushed = 0.012 if robot.profile.gripper.type == "pivot" else 0
    assert np.linalg.norm(moved) == pytest.approx(pushed, abs=1e-6)
    wanted = (by_hand_x(robot), 0.05, 0.05, 1, 0, around_it)
    assert follows.missing(wanted, follows.joints(wanted, robot.home)) < 0.001


def test_the_manifest_says_whether_the_place_follows(folder: Path) -> None:
    robot, closed = library.arm("so101"), JointTargets(library.arm("so101").home, 0)
    plain = adapter.Adapter.of(loaded(folder), robot, 1).state(closed)
    skill = loaded(folder, ("rotation: quarter_turn", "rotation: quarter_turn, follows: true"))
    follows = adapter.Adapter.of(skill, robot, 1).state(closed)
    assert math.dist(plain[:3], follows[:3]) == pytest.approx(0.012, abs=1e-6)
    with pytest.raises(ValidationError, match="follow a cube"):
        Action(space="joint", mode="absolute", rate_hz=10, seconds=5, follows=True)


@pytest.mark.parametrize("action", [(math.nan,) * 6, (0.2, 0, 0.1, 1, 0)])
def test_numbers_that_are_no_hand(action: tuple[float, ...]) -> None:
    so101 = library.arm("so101")
    by_hand = adapter.ByHand(so101, RATE, 1)
    with pytest.raises(adapter.NotForThisArm):
        list(by_hand.way([action], JointTargets(so101.home, 0)))


# --- What fits ---


def model_check(arm: str, skill: LearnedSkill) -> Check:
    robot = library.arm(arm)
    return next(each for each in matcher.compare(skill, planner_for(robot, skill))
                if each.name == "model")  # fmt: skip


def test_three_answers(folder: Path) -> None:
    skill = loaded(folder)
    assert model_check("panda", skill) == Check(
        "model", True, "learned on this kind of arm and 3 more, from 600 simulated examples"
    )
    tested = model_check("gen3lite", skill)
    assert tested.ok
    assert tested.text == (
        "never learned on this kind of arm. Its author tested it there, only in simulation, and it "
        "worked in 62 of 100 (62%, likely 52-71%)"
    )
    nobody = model_check("koch", skill)
    assert nobody.ok  # in simulation, everybody may try it
    assert nobody.text.startswith("never learned on this kind of arm, and nobody has tested it")
    # A simulated test never makes it more than untested.
    assert matcher.level([tested], Trials(0, 0)) is Level.UNTESTED


@pytest.mark.parametrize(
    "change", [("quarter_turn", "rotvec"), ("frame: base", "frame: tool"), ("absolute", "delta")]
)
def test_other_ways_to_say_where_the_hand_goes_do_not_run(
    folder: Path, change: tuple[str, str]
) -> None:
    check = model_check("so101", loaded(folder, change))
    assert (check.ok, "can't run yet" in check.text) == (False, True)


def test_the_commands_say_it_too(folder: Path) -> None:
    def ropaca(*command: str) -> tuple[int, str]:
        done = CliRunner().invoke(app, [*command])
        return done.exit_code, " ".join(done.output.split())

    code, said = ropaca("check", str(folder), "--arm", "gen3lite")
    assert code == 0
    assert "UNTESTED" in said
    assert "only in simulation, and it worked in 62 of 100" in said
    code, said = ropaca("check", str(folder), "--arm", "koch")
    assert code == 0
    assert "nobody has tested it there. It may work or fail" in said
    shown = ropaca("show", str(folder))[1]
    assert "It learned on so101, rx200, wx250s, panda, and was tested on gen3lite" in shown


@pytest.mark.parametrize(
    ("arm", "simulated", "may"),
    [
        ("panda", Trials(0, 0), True),  # it learned there
        ("gen3lite", Trials(0, 0), True),  # its author's numbers are good enough
        ("koch", Trials(0, 0), False),
        ("koch", Trials(19, 19), False),
        ("koch", Trials(9, 20), False),
        ("koch", Trials(10, 20), True),
    ],
)
def test_what_a_real_arm_needs(folder: Path, arm: str, simulated: Trials, may: bool) -> None:
    assert matcher.may_move_a_real(arm, loaded(folder), simulated) is may
    few = loaded(folder, ("trials: 100, successes: 62", "trials: 100, successes: 49"))
    assert matcher.may_move_a_real(arm, few, simulated) is (may and arm != "gen3lite")


# --- Whole runs, in simulation ---


REGION = """\
  gripper: {type: two_finger, min_opening_mm: 35}
  region:
    {shape: table_arc, radius_mm: [170, 300], angle_deg: [-45, 45], height_mm: [0, 60],
     approach: down}
"""


def example(arm: str, seed: int, folder: Path) -> Array:
    """Where the hand should be, ten times a second, while `pick-cube` picks up the red cube."""
    alone = "def cluttered_table(world: World, object: str, speed: float) -> None:\n"
    only = '    world.place("red cube", size=0.025)\n    return\n'
    path = changed_skill(folder, "pick-cube", (alone, alone + only), file="scene.py")
    robot, (path_, skill) = library.arm(arm), library.skill(path)
    options = Options(seed=seed, true_positions=True)
    run = simulate(arm, robot, path_, skill, {"object": "red cube", "speed": 0.5}, options)
    assert run.result is not None
    assert run.result.success, run.result
    targets = recorder.targets(run)[: round((SETTLING + run.seconds) / TICK)]
    every, hand = round(1 / RATE / TICK), Hand(robot)
    first = round(SETTLING / TICK) + every
    return np.array([hand.numbers(row[:-1], row[-1]) for row in targets[first::every]])


@pytest.mark.rendering
@pytest.mark.parametrize("arm", ARMS)
def test_an_example_played_back_picks_up_the_cube(
    folder: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, arm: str
) -> None:
    """The very command that people type. The skill never learned on a Gen3 lite."""
    monkeypatch.setattr(learned, "installed", lambda: True)
    way = tmp_path / "way.json"
    way.write_text(json.dumps(example(arm, 1, tmp_path / "copies").tolist()))
    seconds = ("seconds: 3}", "seconds: 20}")
    loaded(folder, seconds, ("  cameras:", REGION + "  cameras:"))
    body = f"""\
assert [each.shape for each in images.values()] == [(240, 320, 3)]
assert images["front"].std() > 5
way = json.load(open({str(way)!r}))
at = 10 * (calls[0] - 1)
now = way[min(at, len(way) - 1)]
assert math.dist(now[:3], state[:3]) < 0.15, (now, state)
return [tuple(way[min(at + i, len(way) - 1)]) for i in range(10)]"""
    pretend(monkeypatch, tmp_path, body, "global json; import json")
    words = ["run", str(folder), "--arm", arm, "--sim", "--seed", "1", "--headless"]
    done = CliRunner().invoke(app, words)
    assert "It worked." in done.output, done.output
    assert ("never learned on this kind of arm" in done.output) == (arm == "gen3lite")
    assert "Untested on hardware." in done.output
    assert "can't reach" not in done.output


@pytest.mark.rendering
@pytest.mark.parametrize("remembers", [True, False])
def test_only_a_network_that_learned_so_sees_what_the_arm_hides(
    folder: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, remembers: bool
) -> None:
    """The same memory for the whole run, and a new one for the next run."""
    if remembers:
        loaded(folder, ("simulated: true, area", "simulated: true, remembers: true, area"))
    memories, draw = [], standard.picture

    def picture(*given: object) -> object:
        memories.append(given[-1])
        return draw(*given)  # type: ignore[arg-type]

    monkeypatch.setattr(standard, "picture", picture)
    pretend(monkeypatch, tmp_path, HOLD)
    path, skill = library.skill(str(folder))
    for seed in (1, 2):
        simulate("so101", library.arm("so101"), path, skill, {}, Options(seed=seed))
    count = len(memories) // 2
    assert count > 1
    assert (memories[0] is not None) == remembers
    assert all(each is memories[0] for each in memories[:count])
    assert (memories[-1] is memories[0]) != remembers


@pytest.mark.rendering
def test_a_network_that_says_anything_breaks_nothing(
    folder: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, robot: Robot
) -> None:
    """Under the table, inside the arm, far away, and each time on another side."""
    body = """\
places = [(0.25, 0.2, -0.05), (0.3, -0.25, 0.1), (0, 0, 0.1), (3, 3, 3), (0.2, 0.1, 0)]
turn = calls[0] * 1.3
return [(*places[calls[0] % 5], math.cos(turn), math.sin(turn), calls[0] % 2)] * 5"""
    pretend(monkeypatch, tmp_path, body)
    loaded(folder, ("seconds: 3}", "seconds: 8}"))
    path, skill = library.skill(str(folder))
    said: list[str] = []
    arm = robot.profile.model
    run = simulate(arm, robot, path, skill, {}, Options(seed=1), say=said.append)
    assert run.result is not None
    assert run.result.code == "grasp_missed", run.result  # and no fault
    assert not run.trace
    told = " ".join(said)
    assert re.search(r"asked for a faster movement than this arm may do, \d+ times", told)
    assert re.search(r"asked for a place that this arm can't reach, \d+ times", told)
    assert "The arm holds back, because" in told


# --- The camera ---


def view(position: Array, rotation: Array) -> View:
    lens, _, _ = standard.camera(AREA)
    return View(np.full((240, 320, 3), 200, np.uint8), now(), lens, position, rotation)


@pytest.mark.rendering
def test_a_camera_that_looks_elsewhere_is_refused() -> None:
    robot = library.arm("so101")
    hand = Hand(robot).numbers(robot.home, 0)
    _, position, rotation = standard.camera(AREA)
    there = standard.picture(view(position, rotation), AREA, robot, robot.home, hand)
    assert there.shape == (240, 320, 3)
    assert there.max() == 200
    away = view(position + np.array([0, 3, 0]), rotation)
    with pytest.raises(OSError, match="sees too little of the table"):
        standard.picture(away, AREA, robot, robot.home, hand)


def test_the_place_that_networks_know_never_changes() -> None:
    """It follows from the area alone. If this fails, every network that has learned is lost."""
    lens, position, rotation = standard.camera(AREA)
    assert (lens.width, lens.height, lens.cx, lens.cy) == (320, 240, 159.5, 119.5)
    assert lens.fx == lens.fy == pytest.approx(289.705627)
    assert position == pytest.approx([0.724714, 0, 0.565743], abs=1e-6)
    down = math.radians(50)
    assert rotation[:, 2] == pytest.approx([-math.cos(down), 0, -math.sin(down)])


# --- A real arm, which is only played here ---


class Still:
    """A camera that has always seen the same grey table, from where the network knows it."""

    def take(self) -> View:
        _, position, rotation = standard.camera(AREA)
        return replace(view(position, rotation), time=now() - 0.1)


@pytest.mark.rendering
@pytest.mark.keeps_time
def test_a_real_arm_moves_by_hand_too(
    folder: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, arm: ServoArm
) -> None:
    monkeypatch.setattr(controller, "LATEST", 2)  # this computer may be busy
    body = """\
assert images["front"].shape == (240, 320, 3)
return [(state[0] + 0.02 * (-1) ** calls[0], *state[1:])] * 5"""
    pretend(monkeypatch, tmp_path, body)
    config = own.config()
    assert config
    mine = real.mine(library.arm("so101"), config)
    path, skill = library.skill(str(folder))
    said: list[str] = []
    run: Run = perform(
        "so101", mine.robot, path, skill, {}, Options(speed=0.25), mine.backend,
        {"front": Still()}, say=said.append, stop=threading.Event(),
    )  # fmt: skip
    assert run.result is not None
    assert (run.result.success, run.result.message) == (False, "The gripper is empty."), said
    assert run.seconds > 12  # a quarter of the speed takes four times as long


def test_no_real_arm_moves_before_it_worked_in_simulation(
    folder: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, arm: ServoArm
) -> None:
    loaded(folder, ("arms: [so101, rx200", "arms: [rx200"))

    def ropaca(*command: str) -> tuple[int, str]:
        done = CliRunner().invoke(app, [*command])
        return done.exit_code, " ".join(done.output.split())

    before = [servo.place for servo in arm.servos.servos.values()]
    for command in ("run", "test"):
        code, said = ropaca(command, str(folder), "--yes")
        assert code == 3
        assert "at least half of 20 simulated trials. So far, that is no trials." in said
    pretend(monkeypatch, tmp_path, "return [state] * 5")
    path, skill = library.skill(str(folder))
    options = Options(seed=1, test=datetime.now(UTC))
    simulate("so101", library.arm("so101"), path, skill, {}, options)
    code, said = ropaca("run", str(folder), "--yes")
    assert (code, "So far, that is 0 of 1" in said) == (3, True), said
    assert [servo.place for servo in arm.servos.servos.values()] == before


def test_people_hear_how_far_their_camera_is_from_the_one_that_the_network_knows(
    folder: Path, arm: ServoArm
) -> None:
    config, calibration = own.config(), own.calibration()
    assert config
    assert calibration
    _, position, _ = standard.camera(AREA)
    x, y, z = (1000 * position + (0, 300, 0)).tolist()
    place = own.CameraPlace(
        made=calibration.made, width=640, height=480, focal_px=(579, 579), centre_px=(319, 239),
        distortion=[], position_mm=(x, y, z), rotation=(1, 0, 0, 0), error_mm=1,
    )  # fmt: skip
    own.save(calibration.model_copy(update={"cameras": {"front": place}}))
    mine = real.mine(library.arm("so101"), config)
    text = real.about_to(loaded(folder), folder, mine, config, 0.25, Level.UNTESTED, holds=False)
    assert "a place that is 30 cm from your front camera" in text
    assert "Untested on hardware." in text


def test_without_a_test_nothing_is_said_about_one(folder: Path) -> None:
    skill = loaded(folder, (TESTED, ""))
    assert "worked in" not in model_check("gen3lite", skill).text
    assert not matcher.may_move_a_real("gen3lite", skill, Trials(0, 0))
