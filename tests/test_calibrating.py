"""`ropaca calibrate`, with a fake arm, a simulated camera and someone who does what it asks."""

import contextlib
import itertools
import math
import shutil
import threading
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
import pytest
import typer
import yaml
from ropaca_ros import driving
from ropaca_ros.driving import Driving
from ropaca_ros.server import Server
from typer.testing import CliRunner

from boards import BoardArm
from conftest import at_a_port, calibration, set_up
from ropaca import cameras, frames, library, own
from ropaca.calibration.camera import on_table
from ropaca.calibration.sheet import CHECK, POINTS, see
from ropaca.cameras import Image
from ropaca.cli import app, calibrating, keys, real, trials
from ropaca.cli.homemade import Bench
from ropaca.firmware import bare, link
from ropaca.kinematics import Kinematics, plan
from ropaca.matcher import Level
from ropaca.protocol import SceneObject
from ropaca.runtime import controller, run
from ropaca.schemas import Skill
from ropaca.types import Array, View, now
from rosarm import ArmInRos
from servos import RealClock, ServoArm, SlowClock, steps
from test_calibration import Trouble, World, lay_down, show_lens
from test_perception import look, pixels

pytestmark = [pytest.mark.usefixtures("home"), pytest.mark.rendering]


@dataclass
class Scene:
    """Everything the camera is going to see, and where the arm is while it touches the points."""

    truth: View
    lens: list[Image]
    flat: list[tuple[Image, Mapping[str, Array]]]  # the sheet in two places
    later: dict[str, tuple[Image, View]]  # and what happens to it, with where the camera is then


def turn(by: float) -> Array:
    return frames.matrix(frames.from_rpy(0, 0, by))


@pytest.fixture(scope="module")
def scene() -> Scene:
    class Film(World):
        def show(self, things: Mapping[str, tuple[Array, Array]]) -> Image:
            film.append(super().show(things))
            return film[-1]

    film: list[Image] = []
    world = Film(look(side=15), np.random.default_rng(3), Trouble())
    show_lens(world)
    lens = film.copy()
    flat: list[tuple[Image, Mapping[str, Array]]] = [lay_down(world, Trouble()) for _ in range(2)]
    # The sheet stays where it was during the check.
    number, here = world.model.body("flat").mocapid[0], world.truth
    middle = world.data.mocap_pos[number].copy()
    way = frames.matrix(world.data.mocap_quat[number].copy())
    aside = turn(0.1) @ here.rotation
    carried = here.position + np.array([0.05, 0.08, 0])
    later = dict[str, tuple[Image, View]]()
    for name, sheet, there in (
        ("nothing", (middle, way), here),
        ("the camera", (middle, way), look(0.85, 60, 25)),
        (
            "the camera, but not its height",
            (middle, way),
            replace(here, position=carried, rotation=aside),
        ),
        ("the sheet", (middle + np.array([0.02, -0.05, 0]), turn(0.3) @ way), here),
    ):
        world.stand(there)
        later[name] = world.show({"flat": sheet}), there
    world.stand(here)
    later["nobody knows"] = world.show({}), here
    return Scene(here, lens, flat, later)


class Person:
    """Shows the sheet to the camera, puts it on the table and moves the arm."""

    def __init__(self, scene: Scene, arm: ServoArm | BoardArm | ArmInRos) -> None:
        self.scene, self.arm = scene, arm
        self.asked: list[str] = []
        self.touching = iter([*(point for point in POINTS if point != CHECK), CHECK])
        # Held still each time. It never ends, because ropaca shows some of it during a question.
        self.film = itertools.cycle([image for image in scene.lens for _ in range(3)])
        self.slip, self.line = 0.0, "100"

    def ask(self, question: str) -> str:
        self.asked.append(question)
        # The third time that something has to lie on the table, the sheet was moved.
        self.lies = 1 if self.asked.count("Then press Enter.") > 2 else 0
        return "yes" if "yes" in question else self.line if "How long" in question else ""

    @contextlib.contextmanager
    def pressed(self, handle: Callable[[str], None]) -> Iterator[None]:
        assert isinstance(self.arm, ServoArm)
        letter = next(self.touching)
        for i, angle in enumerate(self.scene.flat[letter == CHECK][1][letter]):
            slip = self.slip if (letter == CHECK and i == 0) else 0
            self.arm.servos[i + 1].place = self.arm.encoders.zeros[i] + steps(angle + slip)
        handle("\r")
        yield

    def camera(self, number: int, place: own.CameraPlace | None = None) -> "Person":
        assert (number, place) == (4, None)
        return self

    def picture(self, after: float = -math.inf) -> tuple[Image, float]:
        if "Then press Enter." in self.asked:
            return self.scene.flat[self.lies][0], now()
        return next(self.film), now()

    def close(self) -> None:
        pass


@pytest.fixture
def person(
    scene: Scene, plugged_in: tuple[str, ServoArm], monkeypatch: pytest.MonkeyPatch
) -> Person:
    port, arm = plugged_in
    person = Person(scene, arm)
    monkeypatch.setattr(keys, "ask", person.ask)
    monkeypatch.setattr(keys, "pressed", person.pressed)
    monkeypatch.setattr(cameras, "found", lambda: {4: "a webcam"})
    monkeypatch.setattr(cameras, "Webcam", person.camera)
    # The arm was set up, but not very carefully.
    off = round(steps(math.radians(2)))
    zeros = [zero + (off if i % 2 else -off) for i, zero in enumerate(arm.encoders.zeros)]
    set_up(port, replace(arm, encoders=replace(arm.encoders, zeros=zeros)))
    return person


@pytest.fixture
def with_keys(
    scene: Scene, home: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[tuple[Person, BoardArm]]:
    """The same with hobby servos in the arm, which someone moves with the keys."""
    monkeypatch.setattr(link, "PATIENCE", 0.2)
    monkeypatch.setattr(run, "WARNING", 0.05)
    monkeypatch.setattr(controller, "LATEST", 2)
    monkeypatch.setattr(bare, "SPEED_DPS", 480)
    monkeypatch.setattr(bare, "ACCEL_DPS2", 1920)
    arm = BoardArm.like(library.arm("so101"), SlowClock())
    person = Person(scene, arm)
    letters = iter([*(point for point in POINTS if point != CHECK), None, CHECK, None])
    names = [joint.name for joint in arm.robot.profile.joints]

    def steer(bench: Bench, joint: int | None, part: str) -> None:
        assert all(arm.board.pulse(output) for output in range(6))
        if letter := next(letters):  # or else the arm only has to get out of the way
            angles = scene.flat[letter == CHECK][1][letter]
            pulses = np.array(arm.pulses.zeros) + np.array(arm.pulses.per_radian) * angles
            bench.move(dict(zip(names, pulses, strict=True)))

    def nobody_reaches_under_it(question: str) -> str:
        if question == "Then press Enter.":
            assert not any(arm.board.pulse(output) for output in range(6))
        return person.ask(question)

    monkeypatch.setattr(Bench, "_steer", steer)
    monkeypatch.setattr(keys, "ask", nobody_reaches_under_it)
    monkeypatch.setattr(real, "ask_to_begin", lambda: None)
    monkeypatch.setattr(cameras, "found", lambda: {4: "a webcam"})
    monkeypatch.setattr(cameras, "Webcam", person.camera)

    def answer(data: bytes) -> bytes:
        arm.board.hear(data)
        return arm.board.say()

    with at_a_port(answer) as port:
        ours = calibration(arm)
        off = {name: 2 * (-1) ** i * ours.us_per_deg[name] for i, name in enumerate(ours.zeros)}
        zeros = {name: round(zero + off[name]) for name, zero in ours.zeros.items()}
        own.save(own.Config(arm="so101", port=port))
        own.save(ours.model_copy(update={"zeros": zeros}))
        yield person, arm


@pytest.fixture
def in_ros(
    scene: Scene, home: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[tuple[Person, ArmInRos]]:
    """The same with an arm that runs in ROS, which someone moves with the keys."""
    monkeypatch.setattr(driving, "LATE", 5)  # this computer may be busy
    monkeypatch.setattr(controller, "LATEST", 2)
    arm = ArmInRos.like(library.arm("so101"), RealClock())
    arm.ros.strict = False
    person = Person(scene, arm)
    letters = iter([*(point for point in POINTS if point != CHECK), None, CHECK, None])

    kinematics = Kinematics(arm.robot)

    def steer(self: controller.Controller, step: object, goes_on: object) -> None:
        if letter := next(letters):  # or else the arm only has to get out of the way
            there = scene.flat[letter == CHECK][1][letter]
            place = kinematics.tool(there)
            path = [self.sent.joints, arm.robot.home]
            for above in (0.03, 0.005):  # ropaca doesn't let the hand touch the table
                x, y, z = place.position
                path.append(
                    kinematics.reach(
                        place.model_copy(update={"position": (x, y, z + above)}), there
                    )
                )
            self.follow(plan(kinematics, path, 1))

    monkeypatch.setattr(controller.Controller, "steer", steer)
    monkeypatch.setattr(calibrating, "SPEED", 1)
    monkeypatch.setattr(keys, "ask", person.ask)
    monkeypatch.setattr(real, "ask_to_begin", lambda: None)
    monkeypatch.setattr(cameras, "found", lambda: {4: "a webcam"})
    monkeypatch.setattr(cameras, "Webcam", person.camera)
    folder = library.own_arms() / "in-ros"
    shutil.copytree(arm.robot.file.parent, folder)
    data = arm.robot.profile.model_dump(mode="json") | {"model": "in-ros"}
    (folder / "profile.yaml").write_text(yaml.safe_dump(data))
    arm.robot = library.arm("in-ros")
    own.save(own.Config(arm="in-ros", port="ROS 2"))
    own.save(own.Calibration(arm_model="in-ros", made=datetime.now(UTC)))
    with Server(lambda *_: Driving(arm.ros), "jazzy", home) as server:
        threading.Thread(target=server.serve_forever, args=(0.02,), daemon=True).start()
        yield person, arm
        server.shutdown()


def calibrate(person: Person) -> None:
    config, before = own.config(), own.calibration()
    assert config
    assert before
    calibrating.calibrate(
        "front", person.arm.robot, config, before, threading.Event(), open_browser=False
    )


def test_a_camera_from_beginning_to_end(person: Person, capsys: pytest.CaptureFixture[str]) -> None:
    calibrate(person)
    said, (config, saved) = capsys.readouterr().out, (own.config(), own.calibration())
    assert "The picture now comes from a webcam." in said
    assert "The front camera is calibrated" in said
    assert config
    assert config.cameras == {"front": 4}
    assert saved
    place, truth = saved.cameras["front"], person.scene.truth
    assert place.error_mm < 6
    assert place.name == "a webcam"
    assert place.sheet  # it stayed where it was during the check
    assert "If you move the arm, calibrate the camera again" in said

    # It knows where things are. The zero point of the first joint may still be wrong, but then the
    # camera's place is wrong by the same angle, and the arm goes to the right place all the same.
    assert isinstance(person.arm, ServoArm)
    _, encoders = saved.fit(person.arm.robot)
    left = (np.array(encoders.zeros) - person.arm.encoders.zeros) / steps(1)
    assert np.degrees(abs(left[1:4])).max() < 2  # which it was before
    points = np.array([(0.2, -0.1, 0), (0.25, 0.1, 0), (0.3, 0, 0)])
    turned = points @ frames.matrix(frames.from_rpy(0, 0, left[0]))
    here = cameras.view(np.zeros((480, 640, 3), np.uint8), 0, place)
    assert trials.pixels(here, points) == pytest.approx(pixels(truth, turned), abs=5)


@pytest.mark.keeps_time
def test_an_arm_that_has_to_be_on_while_it_touches(with_keys: tuple[Person, BoardArm]) -> None:
    person, arm = with_keys
    before = own.calibration()
    calibrate(person)
    saved = own.calibration()
    assert before
    assert saved
    assert saved.cameras["front"].error_mm < 6
    # The camera only shows errors of the three joints that lift the hand and tip it.
    truth = calibration(arm)
    for name in list(truth.zeros)[1:4]:
        scale = truth.us_per_deg[name]
        assert abs(before.zeros[name] - truth.zeros[name]) == pytest.approx(abs(2 * scale), abs=1)
        assert abs(saved.zeros[name] - truth.zeros[name]) < abs(2 * scale)
    assert not any(arm.board.pulse(output) for output in range(6))


@pytest.mark.keeps_time
def test_an_arm_in_ros(in_ros: tuple[Person, ArmInRos], capsys: pytest.CaptureFixture[str]) -> None:
    person, _ = in_ros
    calibrate(person)
    saved, said = own.calibration(), capsys.readouterr().out
    assert saved
    place = saved.cameras["front"]
    assert place.error_mm < 6
    assert saved.zeros == {}  # ROS knows them, and ropaca can't change them
    points = np.array([(0.2, -0.1, 0), (0.25, 0.1, 0), (0.3, 0, 0)])
    here = cameras.view(np.zeros((480, 640, 3), np.uint8), 0, place)
    assert trials.pixels(here, points) == pytest.approx(pixels(person.scene.truth, points), abs=5)
    assert "Its motors are on already" in said
    assert "stops a few millimetres above the paper" in said
    assert "other programs in ROS still can" in " ".join(said.split())


def test_a_skill_gets_the_calibrated_camera(
    person: Person, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    skill, config = library.skill("pick-cube")[1], own.config()
    assert config
    with (
        pytest.raises(typer.Exit),
        real.looking(skill, config, real.mine(person.arm.robot, config)),
    ):
        pytest.fail("it can't see anything yet")
    assert "`ropaca calibrate front`" in capsys.readouterr().err

    calibrate(person)
    config, opened = own.config(), list[tuple[int, own.CameraPlace]]()
    assert config

    class Webcam:
        def __init__(self, number: int, place: own.CameraPlace) -> None:
            opened.append((number, place))

        def close(self) -> None:
            opened.pop()

    monkeypatch.setattr(cameras, "Webcam", Webcam)
    monkeypatch.setattr(cameras, "found", lambda: {4: "another", 5: "a webcam"})
    mine = real.mine(person.arm.robot, config)
    with real.looking(skill, config, mine) as eyes:
        assert list(eyes) == ["front"]
        assert opened == [(5, mine.cameras["front"])]
    assert not opened


type Later = Callable[..., tuple[Any, list[str]]]


class Eye:
    """The camera, some time after its calibration."""

    def __init__(self, scene: Scene, happened: str) -> None:
        calibration = own.calibration()
        assert calibration
        self.scene, self.happened = scene, happened
        self.place = calibration.cameras["front"]
        self.hidden = 0  # rows of the picture, from above

    def picture(self, after: float = -math.inf) -> tuple[Image, float]:
        image = self.scene.later[self.happened][0].copy()
        image[: self.hidden] = 90
        return image, now()

    def misses(self) -> float:
        """How far from where it believes them to be things on the table are at most, in mm."""
        here = cameras.view(np.zeros((480, 640, 3), np.uint8), 0, self.place)
        points = np.array([(0.2, -0.1, 0), (0.25, 0.1, 0), (0.3, 0, 0)])
        spots = pixels(self.scene.later[self.happened][1], points)
        there = on_table(spots, here.lens, here.position, here.rotation)
        return float(1000 * np.linalg.norm(there - points[:, :2], axis=1).max())


@pytest.fixture
def later(person: Person, scene: Scene, monkeypatch: pytest.MonkeyPatch) -> Later:
    """Calibrates the camera. Then something happens, and someone gives these answers."""
    calibrate(person)
    monkeypatch.setattr(real, "at_a_terminal", lambda: True)
    monkeypatch.setattr(cameras, "WAKES", 0)

    def happens(what: str, *answers: str) -> tuple[Eye, list[str]]:
        asked, left = list[str](), iter(answers)

        def ask(question: str) -> str:
            asked.append(question)
            return next(left)

        monkeypatch.setattr(keys, "ask", ask)
        return Eye(scene, what), asked

    return happens


def test_a_camera_that_stands_where_it_was(later: Later) -> None:
    before, (eye, asked) = own.calibration(), later("nothing")
    assert real.settle("front", eye, ask=True) == ""
    assert not asked
    assert own.calibration() == before


@pytest.mark.parametrize("what", ["the camera", "the camera, but not its height"])
def test_a_camera_that_was_moved(
    later: Later, what: str, capsys: pytest.CaptureFixture[str]
) -> None:
    before, usual = own.calibration(), later("nothing")[0].misses()
    eye, asked = later(what, "yes" if what == "the camera" else "camera")
    assert eye.misses() > 30
    assert real.settle("front", eye, ask=True) == ""
    assert len(asked) == 1
    said, after = capsys.readouterr().out, own.calibration()
    assert ("a\npicture can't show which" in said) == (what != "the camera")
    assert "slow again until it has worked once" in said
    assert eye.misses() < usual + 3
    assert before
    assert after
    assert after.cameras["front"] == eye.place
    assert eye.place.sheet == before.cameras["front"].sheet
    assert after.model_copy(update={"cameras": before.cameras}) == before


def test_a_sheet_that_was_moved(later: Later) -> None:
    eye, asked = later("the sheet", "sheet")
    before = eye.place
    assert real.settle("front", eye, ask=True) == ""
    assert asked == ["What was moved? [camera/sheet/unsure]"]
    after = own.calibration()
    assert after
    there = after.cameras["front"]
    assert there.model_copy(update={"sheet": before.sheet}) == before
    assert there.sheet
    way = np.subtract(there.sheet.position_mm, before.sheet.position_mm)
    # The first joint's zero point is still wrong, so all directions are off by the same angle.
    assert np.linalg.norm(way) == pytest.approx(math.hypot(20, 50), abs=1)
    assert there.sheet.turn_deg - before.sheet.turn_deg == pytest.approx(math.degrees(0.3), abs=1)


@pytest.mark.parametrize(("what", "answer"), [("the sheet", "unsure"), ("the camera", "no")])
def test_nobody_knows_what_was_moved(later: Later, what: str, answer: str) -> None:
    before, (eye, _) = own.calibration(), later(what, answer)
    with pytest.raises(OSError, match="Run `ropaca calibrate front`"):
        real.settle("front", eye, ask=True)
    assert own.calibration() == before


def test_a_camera_that_is_put_back_during_the_question(
    later: Later, monkeypatch: pytest.MonkeyPatch
) -> None:
    usual, (eye, _) = later("nothing")[0].misses(), later("the camera")
    asked = list[str]()

    def ask(question: str) -> str:
        asked.append(question)
        eye.happened = "nothing"
        return "yes"

    monkeypatch.setattr(keys, "ask", ask)
    real.settle("front", eye, ask=True)
    assert len(asked) == 2  # the first answer was about a place where it no longer was
    assert eye.misses() < usual + 3


def test_a_sheet_that_the_camera_does_not_see(later: Later) -> None:
    before = own.calibration()
    eye, asked = later("nobody knows")
    assert "doesn't see the printed sheet" in real.settle("front", eye, ask=True)
    seen = later("nothing")[0].picture()[0]
    corners = see(seen)
    assert corners
    half = round(float(np.median(corners.pixels[:, 1])))
    eye.happened, eye.hidden = "nothing", half
    note = real.settle("front", eye, ask=True)
    assert note == (
        "The camera sees too little of the printed sheet, so nobody notices if the front camera "
        "was moved."
    )
    # It sees that something was moved, but not where the camera is now.
    eye.happened = "the camera"
    corners = see(eye.scene.later["the camera"][0])
    assert corners
    eye.hidden = round(float(np.median(corners.pixels[:, 1])))
    with pytest.raises(OSError, match=r"was moved, .* only a part of the sheet"):
        real.settle("front", eye, ask=True)
    eye.place = eye.place.model_copy(update={"sheet": None})  # calibrated without it
    assert "didn't stay on the table" in real.settle("front", eye, ask=True)
    assert not asked
    assert own.calibration() == before


def test_only_a_person_can_say_what_was_moved(
    later: Later, monkeypatch: pytest.MonkeyPatch
) -> None:
    eye, asked = later("the camera")
    with pytest.raises(OSError, match="run `ropaca doctor` in a terminal"):
        real.settle("front", eye, ask=False)
    monkeypatch.setattr(real, "at_a_terminal", lambda: False)
    with pytest.raises(OSError, match="run `ropaca doctor` in a terminal"):
        real.settle("front", eye, ask=True)
    assert not asked


def test_a_run_goes_by_the_new_place(
    later: Later, person: Person, monkeypatch: pytest.MonkeyPatch
) -> None:
    eye, _ = later("the camera", "yes", "no")  # and then not "go"
    (folder, skill), config = library.skill("pick-cube"), own.config()
    assert config
    mine = real.mine(person.arm.robot, config)
    monkeypatch.setattr(real, "looking", lambda *given: contextlib.nullcontext({"front": eye}))
    used = list[real.Mine]()

    def speed_for(skill: Skill, folder: Path, mine: real.Mine) -> float:
        used.append(mine)
        return 1

    monkeypatch.setattr(real, "speed_for", speed_for)
    say, stop = list[str]().append, threading.Event()
    with pytest.raises(typer.Exit):
        real.run("so101", mine, folder, skill, {}, config, Level.UNTESTED, say, stop)
    later("the camera", "no")
    with pytest.raises(typer.Exit):
        trials.test("so101", mine, folder, skill, {}, config, Level.UNTESTED, 1, 1, say, stop)
    for each in used:
        assert each.calibration != mine.calibration
        assert each.cameras == {"front": eye.place}
        assert each.calibration == real.mine(person.arm.robot, config).calibration
    assert len(used) == 2


def test_doctor_looks_for_the_sheet(later: Later, monkeypatch: pytest.MonkeyPatch) -> None:
    eye, _ = later("nothing")
    eye.close = lambda: None
    monkeypatch.setattr(cameras, "Webcam", lambda number, place: eye)
    monkeypatch.setattr(real, "at_a_terminal", lambda: False)
    said = " ".join(CliRunner().invoke(app, ["doctor"]).output.split())
    assert "mm off. It sees the printed sheet where that should be." in said
    eye.happened = "the camera"
    done = CliRunner().invoke(app, ["doctor", "--json"])
    assert done.exit_code == 4
    assert "The front camera or the printed sheet was moved." in done.stdout


def test_a_check_that_fails(person: Person, capsys: pytest.CaptureFixture[str]) -> None:
    person.slip = math.radians(5)
    before = own.calibration()
    with pytest.raises(typer.Exit):
        calibrate(person)
    assert own.calibration() == before
    assert "Nothing was saved." in capsys.readouterr().err


def test_a_sheet_that_was_printed_too_small(
    person: Person, capsys: pytest.CaptureFixture[str]
) -> None:
    person.line = "94,5"
    with pytest.raises(typer.Exit):
        calibrate(person)
    assert "Print the sheet again" in " ".join(capsys.readouterr().err.split())


def test_outlines_are_where_the_things_belong() -> None:
    here = look(side=20)
    cube = SceneObject(
        name="red cube",
        shape="cube",
        colour="red",
        size=(0.03, 0.03, 0.03),
        position=(0.2, 0.05, 0.015),
        turn=0.4,
    )
    assert trials.outlined(here, (cube,)).any()
    points = np.array([(0.2, 0.05, 0), (0.25, -0.1, 0.03)])
    assert trials.pixels(here, points) == pytest.approx(pixels(here, points), abs=1e-6)
    assert trials.where(cube) == (
        "20 cm in front of the middle of the arm's base, and 5 cm to the left, turned by 23° "
        "anticlockwise"
    )
    block = cube.model_copy(update={"shape": "block", "size": (0.06, 0.03, 0.03), "turn": 2})
    assert "longer side pointing away from the arm, and then turned by 115°" in trials.where(block)
