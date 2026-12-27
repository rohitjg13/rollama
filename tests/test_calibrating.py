"""`ropaca calibrate`, with a fake arm, a simulated camera and someone who does what it asks."""

import contextlib
import math
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass, replace

import numpy as np
import pytest
import typer

from conftest import set_up
from ropaca import cameras, frames, library, own
from ropaca.calibration.sheet import CHECK, POINTS
from ropaca.cameras import Image
from ropaca.cli import calibrating, keys, real, trials
from ropaca.protocol import SceneObject
from ropaca.types import Array, View, now
from servos import ServoArm, steps
from test_calibration import Trouble, World, lay_down, show_lens
from test_perception import look, pixels

pytestmark = [pytest.mark.usefixtures("home"), pytest.mark.rendering]


@dataclass
class Scene:
    """Everything the camera is going to see, and where the arm is while it touches the points."""

    truth: View
    lens: list[Image]
    flat: list[tuple[Image, Mapping[str, Array]]]  # the sheet in two places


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
    return Scene(world.truth, lens, [lay_down(world, Trouble()) for _ in range(2)])


class Person:
    """Shows the sheet to the camera, puts it on the table and moves the arm."""

    def __init__(self, scene: Scene, arm: ServoArm) -> None:
        self.scene, self.arm = scene, arm
        self.asked: list[str] = []
        self.touching = iter([*(point for point in POINTS if point != CHECK), CHECK])
        self.film = iter([image for image in scene.lens for _ in range(3)])  # held still
        self.slip, self.line = 0.0, "100"

    def ask(self, question: str) -> str:
        self.asked.append(question)
        # The third time that something has to lie on the table, the sheet was moved.
        self.lies = 1 if self.asked.count("Then press Enter.") > 2 else 0
        return "yes" if "yes" in question else self.line if "How long" in question else ""

    @contextlib.contextmanager
    def pressed(self, handle: Callable[[str], None]) -> Iterator[None]:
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
        if "Press Enter once you hold it." in self.asked:
            return self.scene.flat[self.lies][0], now()
        return next(self.film, self.scene.lens[-1]), now()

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


def calibrate(person: Person) -> None:
    config, before = own.config(), own.calibration()
    assert config
    assert before
    calibrating.calibrate("front", person.arm.robot, config, before, open_browser=False)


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

    # It knows where things are. The zero point of the first joint may still be wrong, but then the
    # camera's place is wrong by the same angle, and the arm goes to the right place all the same.
    _, encoders = saved.fit(person.arm.robot)
    left = (np.array(encoders.zeros) - person.arm.encoders.zeros) / steps(1)
    assert np.degrees(abs(left[1:4])).max() < 2  # which it was before
    points = np.array([(0.2, -0.1, 0), (0.25, 0.1, 0), (0.3, 0, 0)])
    turned = points @ frames.matrix(frames.from_rpy(0, 0, left[0]))
    here = cameras.view(np.zeros((480, 640, 3), np.uint8), 0, place)
    assert trials.pixels(here, points) == pytest.approx(pixels(truth, turned), abs=5)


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
