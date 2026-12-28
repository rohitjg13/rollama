"""How well a camera gets calibrated, with a simulated sheet, lens, arm and hand.

`uv run python tests/test_calibration.py 60 1000` measures it in 60 random setups, starting with
seed 1000, and prints the result. All of this is untested on hardware.
"""

import colorsys
import contextlib
import functools
import math
import re
import sys
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import Any

import cv2
import mujoco
import numpy as np
import pytest

from ropaca import frames, library
from ropaca.calibration import NotGoodEnough, NotSeen, camera, sheet, touch
from ropaca.calibration.sheet import CHECK, CORNERS, POINTS, SQUARE, Paper, Seen, see
from ropaca.cameras import Image, view
from ropaca.kinematics import Kinematics, OutOfReach
from ropaca.objects import COLOURS, Colour, Thing
from ropaca.own import CameraPlace
from ropaca.perception import find, pictures
from ropaca.protocol import Pose
from ropaca.robot import TOOL, Robot
from ropaca.sim.scene import PAINT
from ropaca.types import Array, Lens, View
from test_perception import LENS, look, pixels

FINE = 8  # pixels for each millimetre of paper
CUBE = 0.03


def turned(angle: float) -> Array:
    return frames.matrix(frames.from_rpy(0, 0, angle))


def boxes(paper: Paper) -> list[tuple[int, Array]]:
    """What the PDF draws: 1 for white or 0 for black, and the left, bottom, width and height of
    boxes, in millimetres."""
    drawn = re.findall(r"^([01]) g (.* re) f$", sheet.pdf(paper).decode(), re.MULTILINE)
    return [
        (int(colour), np.array(numbers.replace("re", "").split(), float).reshape(-1, 4))
        for colour, numbers in drawn
    ]


@functools.cache
def printed(paper: Paper) -> Image:
    """The page, except for its text."""
    width, height = sheet.SIZES[paper]
    page = np.full((round(height * FINE), round(width * FINE), 3), 255, np.uint8)
    for colour, drawn in boxes(paper):
        for left, bottom, wide, high in drawn:
            ends = np.array([height - bottom - high, height - bottom, left, left + wide])
            top, low, start, end = (ends * FINE).round().astype(int)
            page[top:low, start:end] = 255 * colour
    return page


def page_corners(paper: Paper) -> Array:
    """Top left, top right, bottom right and bottom left, in the frame of the sheet."""
    width, height = np.array(sheet.SIZES[paper]) / 1000
    top = sheet.MARGIN / 1000 + sheet.ROWS * SQUARE / 2
    x, low = width / 2, top - height
    return np.array([(-x, top, 0), (x, top, 0), (x, low, 0), (-x, low, 0)])


# --- One step at a time ---------------------------------------------------------------------------


def photo(
    here: View, x: float = 0.2, y: float = 0, turn: float = 0.4, paper: Paper = "a4"
) -> Image:
    """The sheet on the table, drawn without a renderer. Only for lenses that bend nothing."""
    page = printed(paper)[:: FINE // 4, :: FINE // 4]
    height, width = page.shape[:2]
    ends = pixels(here, page_corners(paper) @ turned(turn).T + (x, y, 0)) * 2 + 0.5
    edge = np.array([(0, 0), (width, 0), (width, height), (0, height)]) - 0.5
    way = cv2.getPerspectiveTransform(edge.astype(np.float32), ends.astype(np.float32))
    size = here.lens.width, here.lens.height
    large = cv2.warpPerspective(page, way, (2 * size[0], 2 * size[1]), borderValue=(90, 90, 90))
    return cv2.resize(large, size, interpolation=cv2.INTER_AREA).astype(np.uint8)


def seen_from(here: View, turn: float = 0) -> Seen:
    """All corners, exactly where they are in the picture. The sheet lies at x = 0.2."""
    x, y = np.meshgrid(np.arange(-1.5, 2) * SQUARE, np.arange(-2, 3) * SQUARE)
    corners = np.column_stack([x.ravel(), y.ravel()])
    there = np.column_stack([corners, np.zeros(len(corners))]) @ turned(turn).T + (0.2, 0, 0)
    return Seen(here.lens.width, here.lens.height, corners, pixels(here, there), blur=2)


@pytest.mark.parametrize("paper", ["a4", "letter"])
def test_the_page_is_drawn_to_scale(paper: Paper) -> None:
    file = sheet.pdf(paper).decode()
    width, height = sheet.SIZES[paper]
    found = re.search(r"MediaBox \[0 0 (\S+) (\S+)\]", file)
    assert found
    assert [float(side) * 25.4 / 72 for side in found.groups()] == pytest.approx(
        [width, height], abs=0.01
    )
    assert "2.834645669291339 0 0 2.834645669291339 0 0 cm" in file  # points in a millimetre

    (_, squares), *_, (_, ruler) = boxes(paper)
    assert len(squares) == sheet.COLUMNS * sheet.ROWS / 2
    assert squares[:, 2:] == pytest.approx(1000 * SQUARE)
    marks = (ruler[1:, 0] + ruler[1:, 2] / 2).tolist()
    assert marks[-1] - marks[0] == pytest.approx(100)
    # Nothing is so close to the edge that a printer leaves it out.
    everything = np.vstack([drawn for _, drawn in boxes(paper)])
    assert everything[:, :2].min() > 12
    assert (everything[:, :2] + everything[:, 2:]).max(axis=0).tolist() < [width - 12, height - 12]
    lines = [float(y) for y in re.findall(r" (\S+) Td", file)]
    assert min(lines) > 12


def test_a_reader_finds_every_part_of_the_file() -> None:
    file = sheet.pdf("a4")
    table = int(file.split(b"startxref\n")[1].split()[0])
    assert file[table:].startswith(b"xref\n0 6\n")
    for number, line in enumerate(file[table:].splitlines()[3:8], 1):
        assert file[int(line[:10]) :].startswith(b"%d 0 obj" % number)
    stream = file.split(b"stream\n")[1].removesuffix(b"\nend")
    assert b"/Length %d " % len(stream) in file


@pytest.mark.parametrize("paper", ["a4", "letter"])
def test_the_sheet_is_found_where_it_is(paper: Paper) -> None:
    seen = see(photo(look(), paper=paper))
    assert seen
    there = np.column_stack([seen.corners, np.zeros(CORNERS)]) @ turned(0.4).T + (0.2, 0, 0)
    assert seen.pixels == pytest.approx(pixels(look(), there), abs=0.25)
    assert seen.blur < camera.BLURRED


def test_a_sheet_that_is_partly_hidden() -> None:
    whole, image = see(photo(look())), photo(look())
    assert whole
    image[:, 320:] = 90
    part = see(image)
    assert part
    assert 6 <= len(part.corners) < CORNERS
    assert part.pixels[:, 0].max() < 320
    same = {tuple(corner): place for corner, place in zip(whole.corners, whole.pixels, strict=True)}
    places = [same[tuple(corner)] for corner in part.corners]
    assert part.pixels == pytest.approx(np.array(places), abs=0.1)


def test_a_picture_without_the_sheet() -> None:
    noise = np.random.default_rng(0).integers(0, 255, (480, 640, 3), np.uint8)
    assert see(noise) is None
    assert see(np.zeros_like(noise)) is None


def test_which_pictures_are_worth_keeping() -> None:
    sharp = see(photo(look()))
    assert sharp
    assert camera.advice(sharp, sharp, []) is None
    # The same again, and then a little and a lot of tilt.
    for view_, new in (look(), False), (look(angle=57), False), (look(angle=80), True):
        seen = see(photo(view_))
        assert (camera.advice(seen, seen, [sharp]) is None) == new
    assert "sheet" in (camera.advice(None, sharp, []) or "")
    assert "still" in (camera.advice(sharp, None, []) or "")
    later = replace(sharp, pixels=sharp.pixels + 2)
    assert "still" in (camera.advice(later, sharp, []) or "")
    far = seen_from(look(1.6))
    assert "closer" in (camera.advice(far, far, []) or "")


@pytest.mark.parametrize("shape", [(1, 6), (6, 1)])
def test_a_blurred_picture_is_not_kept(shape: tuple[int, int]) -> None:
    """A hand that moves blurs a picture in one direction only."""
    seen = see(cv2.blur(photo(look(0.5), turn=0), shape).astype(np.uint8))
    assert seen
    assert "sharp" in (camera.advice(seen, seen, []) or "")


BENDS = (-0.1, 0.03, 0.001, -0.001)
WEBCAM = Lens(640, 480, 560, 561, 325, 236, BENDS)
AROUND = [(50 + 15 * math.cos(way), 60 * math.sin(way), way) for way in np.arange(0, math.tau, 0.6)]


def shown(lens: Lens = WEBCAM) -> list[Seen]:
    return [seen_from(look(0.45, angle, side, lens), turn) for angle, side, turn in AROUND]


def test_the_lens() -> None:
    found = camera.lens(shown())
    here = found.lens
    values = here.fx, here.fy, here.cx, here.cy
    assert values == pytest.approx((560, 561, 325, 236), abs=0.5)
    assert here.distortion[:4] == pytest.approx(BENDS, abs=0.01)
    assert found.error_px < 0.05
    assert found.focal_error < 0.001


def test_pictures_that_say_too_little_about_the_lens() -> None:
    with pytest.raises(NotGoodEnough, match="only 3 good pictures"):
        camera.lens(shown()[:3])
    same = [seen_from(look(0.4 + 0.03 * i, 80, lens=WEBCAM), i) for i in range(12)]
    with pytest.raises(NotGoodEnough, match="same angle"):
        camera.lens(same)
    chance = np.random.default_rng(0)
    bent = [replace(s, pixels=s.pixels + chance.normal(0, 2, s.pixels.shape)) for s in shown()]
    with pytest.raises(NotGoodEnough, match="bent"):
        camera.lens(bent)


def test_where_the_camera_is() -> None:
    here = look(0.8, 50, 20, WEBCAM)
    placed = camera.place(seen_from(here, 0.3), WEBCAM)
    sheet_to_base = turned(0.3)
    assert sheet_to_base @ placed.position + (0.2, 0, 0) == pytest.approx(here.position, abs=1e-4)
    assert sheet_to_base @ placed.rotation == pytest.approx(here.rotation, abs=1e-4)
    assert placed.error_mm < 0.01


def test_pictures_that_do_not_show_where_the_camera_is() -> None:
    here = look(0.8, 50, 20)
    good = seen_from(here)
    wavy = good.pixels + 4 * np.sin(good.pixels / 20)
    for seen, problem in (
        (None, "doesn't see"),
        (replace(good, width=1280, height=960), "1280 x 960"),
        (replace(good, corners=good.corners[:9], pixels=good.pixels[:9]), "only a part"),
        (seen_from(look(1.6)), "too small"),
        (seen_from(look(0.5, 15)), "higher"),
        (replace(good, pixels=wavy), "flat"),
    ):
        with pytest.raises(NotGoodEnough, match=problem):
            camera.place(seen, LENS)


def test_what_was_moved() -> None:
    here = look(0.75, 50, 20, WEBCAM)
    touched = touch.Touched((0.2, 0), 0.3, np.zeros(5), {"A": 1})
    seen = seen_from(here, 0.3)
    place = camera.in_base(WEBCAM, camera.place(seen, WEBCAM), touched)
    with pytest.raises(NotSeen, match="didn't stay"):
        camera.moved(seen, place)
    place = camera.remember([seen], place)
    assert place.sheet
    assert (*place.sheet.position_mm, place.sheet.turn_deg) == pytest.approx(
        (200, 0, math.degrees(0.3)), abs=0.1
    )
    assert camera.moved(seen, place) is None
    around = turned(0.2)
    for there, alone in (
        (look(0.76, 50, 20, WEBCAM), None),  # by 1 cm, and things seem to be 3 mm beside
        (look(0.65, 50, 20, WEBCAM), False),  # the sheet stays in the middle of the picture
        (replace(here, position=here.position + np.array([0, 0, 0.05])), False),
        # Pushed over the table, and turned about an upright axis.
        (replace(here, position=around @ here.position, rotation=around @ here.rotation), True),
    ):
        found = camera.moved(seen_from(there, 0.3), place)
        assert (found and bool(found.sheet)) == alone
        if found:
            assert found.camera.position_mm == pytest.approx(1000 * there.position, abs=1)
            assert frames.matrix(found.camera.rotation) == pytest.approx(there.rotation, abs=1e-3)
    # The sheet is turned where it lies.
    found = camera.moved(seen_from(here, 0.5), place)
    assert found
    assert found.sheet
    assert found.sheet.sheet
    assert found.sheet.sheet.turn_deg == pytest.approx(math.degrees(0.5), abs=0.1)
    assert found.sheet.position_mm == place.position_mm


@functools.cache
def so101() -> Kinematics:
    return Kinematics(library.arm("so101"))


def touches(kinematics: Kinematics, zeros: Array, letters: str = "ABCDE") -> dict[str, Array]:
    """What the joints read at these points. The sheet lies at x = 0.2, turned by 1.2."""
    found: dict[str, Array] = {}
    for letter in letters:
        x, y = turned(1.2)[:2, :2] @ POINTS[letter] + (0.2, 0)
        pose = Pose(position=(x, y, 0.001), rotation=frames.pointing_down(len(found)))
        lean = math.radians(40)
        joints = kinematics.reach(pose, kinematics.robot.home, tilt=lean, turn=math.pi)
        found[letter] = joints - zeros
    return found


@pytest.mark.parametrize("arm", ["so101", "sketch", "panda"])
def test_touches_show_where_the_sheet_is_and_which_zeros_are_wrong(arm: str, sketch: Robot) -> None:
    kinematics = (
        so101() if arm == "so101" else Kinematics(sketch if arm == "sketch" else library.arm(arm))
    )
    zeros = np.zeros(len(kinematics.robot.home))
    good = touch.fit(kinematics, touches(kinematics, zeros))
    assert good.shift == pytest.approx(zeros, abs=1e-9)  # what is right stays as it is
    assert (*good.position, good.turn) == pytest.approx((0.2, 0, 1.2), abs=0.002)
    assert max(good.errors_mm.values()) < 1.5

    zeros[1:4] = np.radians([3, -2, 3])
    found = touch.fit(kinematics, touches(kinematics, zeros))
    assert max(found.errors_mm.values()) < 1.5
    for joints in touches(kinematics, zeros, "F").values():
        there, wrong = (kinematics.tool(joints + shift).position for shift in (zeros, 0 * zeros))
        assert math.dist(there, wrong) > 0.01
        assert math.dist(there, kinematics.tool(joints + found.shift).position) < 0.004


def test_mistakes_with_the_touches() -> None:
    kinematics, zeros = so101(), np.radians([1, -2, 2, 1, 0])
    good = touches(kinematics, zeros)
    with pytest.raises(NotGoodEnough, match="at least 4"):
        touch.fit(kinematics, {letter: good[letter] for letter in "ABC"})

    with pytest.raises(touch.Mistaken, match="At B, the fingertips were on D") as wrong:
        touch.fit(kinematics, good | {"B": good["D"]})
    assert wrong.value.letter == "B"
    slipped = good["C"] + np.radians([6, 0, 0, 0, 0])
    with pytest.raises(touch.Mistaken, match=r"touch at C is \d+ mm off") as wrong:
        touch.fit(kinematics, good | {"C": slipped})
    assert wrong.value.letter == "C"
    with pytest.raises(touch.Mistaken, match="don't fit together") as wrong:
        touch.fit(kinematics, good | {"A": good["B"], "B": good["A"]})
    assert (wrong.value.letter, wrong.value.joint) == (None, None)

    for joint, name in enumerate(["shoulder_pan", "shoulder_lift", "elbow_flex", "wrist_flex"]):
        signs = np.where(np.arange(5) == joint, -1, 1)
        with pytest.raises(touch.Mistaken, match=f"`{name}` seems to count backwards") as wrong:
            touch.fit(kinematics, {letter: signs * read for letter, read in good.items()})
        assert wrong.value.joint == joint
    with pytest.raises(touch.Mistaken, match="zero point of `elbow_flex` is about") as wrong:
        touch.fit(kinematics, touches(kinematics, np.radians([0, 0, 20, 0, 0])))
    assert wrong.value.joint == 2


def blank_sheet(seed: int, backwards: int | None) -> str:
    """Touches the corners of an A4 sheet, with its long side towards the arm, while one joint may
    count backwards. Zero points are up to 3 degrees off, and touches 2 mm. Says what comes out."""
    chance, kinematics = np.random.default_rng(seed), so101()
    corners = {"A": (0, 0.1485), "B": (0.21, 0.1485), "C": (0.21, -0.1485), "D": (0, -0.1485)}
    zeros, signs = np.radians(chance.uniform(-3, 3, 5)), np.ones(5)
    if backwards is not None:
        signs[backwards] = -1
    read: dict[str, Array] = {}
    while len(read) < 4:
        x, y, turn = chance.uniform((0.1, -0.02, -0.1), (0.14, 0.02, 0.1))
        for letter, corner in corners.items():
            way = chance.uniform(0, math.tau)
            point = turned(turn)[:2, :2] @ corner + (x, y)
            point += 0.002 * np.array([math.cos(way), math.sin(way)])
            try:
                read[letter] = signs * (hold(kinematics, point, chance) - zeros)
            except OutOfReach:
                read.clear()  # the whole sheet has to lie somewhere else
                break
    try:
        touch.fit(kinematics, read, corners)
    except touch.Mistaken as mistake:
        named = mistake.joint == backwards and "backwards" in str(mistake)
        return "named" if named else "refused"
    return "accepted"


def test_a_blank_sheet_shows_which_joint_counts_backwards() -> None:
    """All but `wrist_roll`, which hardly moves the fingertips. `measure` tries more of them."""
    for seed in range(2):
        assert blank_sheet(seed, None) == "accepted"
        assert [blank_sheet(seed, joint) for joint in range(4)] == ["named"] * 4


# --- All of it ------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Trouble:
    """How much goes wrong without anyone noticing."""

    bend: float = 0.001  # metres, of a sheet that is held against a book
    hand: tuple[float, float] = (0.001, 0.002)  # how far a touch is beside its point
    play: float = 0  # degrees, between a joint and its encoder, as a standard deviation
    size: float = 1  # of the printed sheet. 1 is right
    focus: float = 1  # by how much the focal length changes after the calibration


class World:
    """A table, a sheet and six cubes, and pictures of them from a camera with a lens like a
    webcam's."""

    def __init__(self, truth: View, chance: np.random.Generator, trouble: Trouble) -> None:
        self.truth, self.chance = truth, chance
        scene, box = mujoco.MjSpec(), mujoco.mjtGeom.mjGEOM_BOX
        page = printed("a4")
        height, width = page.shape[:2]
        kind = mujoco.mjtTexture.mjTEXTURE_2D
        ink = scene.add_texture(name="page", type=kind, width=width, height=height, nchannel=3)
        ink.data = (15 + page * 0.85).astype(np.uint8).tobytes()
        paper = scene.add_material(name="page", specular=0.1, shininess=0.1)
        paper.textures[mujoco.mjtTextureRole.mjTEXROLE_RGB] = "page"
        _add_sheet(scene, "flat", 0, trouble.size)
        _add_sheet(scene, "held", trouble.bend, trouble.size)
        for colour in COLOURS:
            body = scene.worldbody.add_body(name=colour, mocap=True)
            paint = colorsys.hsv_to_rgb(*PAINT[colour])
            body.add_geom(type=box, size=[CUBE / 2] * 3, rgba=(*paint, 1))
        table = (0.2, 0, -0.0201)  # a little lower than the sheet
        grey = chance.uniform(0.1, 0.9)
        scene.worldbody.add_geom(
            type=box, size=(0.6, 0.8, 0.02), pos=table, rgba=(grey, grey, grey, 1)
        )
        scene.worldbody.add_light(
            type=mujoco.mjtLightType.mjLIGHT_DIRECTIONAL,
            pos=(0.2, 0, 1.5),
            dir=(*chance.uniform(-0.5, 0.5, 2), -1),
            diffuse=[0.35] * 3,
        )
        scene.visual.headlight.ambient[:], scene.visual.headlight.diffuse[:] = 0.45, 0.15

        # MuJoCo's lens is perfect. So it draws a larger picture, and this says where in there each
        # quarter of a pixel of the real one looks.
        lens = truth.lens
        rows, columns = np.mgrid[: 2 * lens.height, : 2 * lens.width].reshape(2, -1) / 2 - 0.25
        rays = pictures.straighten(np.column_stack([columns, rows]), lens)
        focal = 1.8 * lens.fx
        width, height = np.ceil(2 * focal * abs(rays).max(axis=0)).astype(int) + 2
        places = rays * focal + ((width - 1) / 2, (height - 1) / 2)
        self._places = places.reshape(2 * lens.height, 2 * lens.width, 2).astype(np.float32)
        scene.visual.global_.offwidth, scene.visual.global_.offheight = width, height
        scene.worldbody.add_camera(
            name="camera",
            pos=truth.position,
            quat=frames.quaternion(truth.rotation @ np.diag([1, -1, -1])),
            fovy=math.degrees(2 * math.atan(height / 2 / focal)),
        )
        scene.compiler.balanceinertia = True  # a sheet that is perfectly flat has a strange one
        self.model = scene.compile()
        self.data = mujoco.MjData(self.model)
        self.renderer = mujoco.Renderer(self.model, height, width)

    def stand(self, truth: View) -> None:
        """Moves the camera there."""
        self.truth, camera = truth, self.model.camera("camera")
        camera.pos[:] = truth.position
        camera.quat[:] = frames.quaternion(truth.rotation @ np.diag([1, -1, -1]))

    def show(self, things: Mapping[str, tuple[Array, Array]]) -> Image:
        """A picture of these things, at these positions and rotations, and of nothing else."""
        self.data.mocap_pos[:] = (0, 0, -5)
        for name, (position, rotation) in things.items():
            number = self.model.body(name).mocapid[0]
            self.data.mocap_pos[number] = position
            self.data.mocap_quat[number] = frames.quaternion(rotation)
        mujoco.mj_forward(self.model, self.data)
        self.renderer.update_scene(self.data, "camera")
        large: Any = cv2.remap(self.renderer.render(), self._places, None, cv2.INTER_LINEAR)
        size = self.truth.lens.width, self.truth.lens.height
        image = cv2.resize(large, size, interpolation=cv2.INTER_AREA).astype(np.float32)
        image = cv2.GaussianBlur(image, (0, 0), 0.8) + self.chance.normal(0, 3, image.shape)
        # A webcam also compresses its pictures.
        _, file = cv2.imencode(".jpg", image.clip(0, 255)[..., ::-1].astype(np.uint8))
        back = cv2.imdecode(file, cv2.IMREAD_COLOR_RGB)
        assert back is not None
        return back.astype(np.uint8)


def _add_sheet(scene: mujoco.MjSpec, name: str, bend: float, size: float) -> None:
    """Its middle is `bend` higher than its upper and lower edge."""
    (_, top, _), (right, _, _), (_, low, _), _ = page_corners("a4")
    side, down = (grid.ravel() for grid in np.meshgrid((0, 1), np.linspace(0, 1, 17)))
    curve = 4 * bend * down * (1 - down)
    middle = top / (top - low)  # of the board, where the height has to be 0
    curve -= 4 * bend * middle * (1 - middle)
    corners = np.column_stack([(2 * side - 1) * right, top + down * (low - top), curve]) * size
    faces = [face for i in range(0, 32, 2) for face in ((i, i + 2, i + 1), (i + 1, i + 2, i + 3))]
    mesh = scene.add_mesh(name=name, inertia=mujoco.mjtMeshInertia.mjMESH_INERTIA_SHELL)
    mesh.uservert, mesh.usertexcoord = corners.ravel(), np.column_stack([side, down]).ravel()
    mesh.userface = mesh.userfacetexcoord = np.ravel(faces)
    body = scene.worldbody.add_body(name=name, mocap=True)
    kind = mujoco.mjtGeom.mjGEOM_MESH
    body.add_geom(type=kind, meshname=name, material="page", contype=0, conaffinity=0)


@functools.cache
def fingertips(robot: Robot) -> Array:
    """The end of the closed hand, as points in the tool's frame."""
    model, data = robot.model, mujoco.MjData(robot.model)
    data.qpos[:] = robot.qpos(robot.home, 0)
    mujoco.mj_forward(model, data)
    tool, found = data.site(TOOL), []
    for i in np.flatnonzero(model.geom_type == mujoco.mjtGeom.mjGEOM_MESH):
        mesh = model.mesh(model.geom_dataid[i])
        points = model.mesh_vert[mesh.vertadr[0] :][: mesh.vertnum[0]]
        there = points @ data.geom_xmat[i].reshape(3, 3).T + data.geom_xpos[i] - tool.xpos
        found.append(there @ tool.xmat.reshape(3, 3))
    points = np.vstack(found)
    near: Array = points[(abs(points) < 0.03).all(axis=1)]
    return near


def hold(kinematics: Kinematics, point: Array, chance: np.random.Generator) -> Array:
    """The joints while the closed fingers stand on this point of the table, a little askew."""
    robot, (lean, side) = kinematics.robot, chance.normal(0, math.radians(12), 2)
    down = frames.matrix(frames.pointing_down(chance.uniform(-math.pi, math.pi)))
    rotation = frames.quaternion(frames.matrix(frames.from_rpy(lean, side, 0)) @ down)
    height = 0.0
    for _ in range(3):
        pose = Pose(position=(point[0], point[1], height), rotation=rotation)
        joints = kinematics.reach(pose, robot.home, tilt=math.radians(50), turn=math.pi)
        hand = kinematics.tool(joints).rotation
        assert hand
        height = -float((fingertips(robot) @ frames.matrix(hand).T)[:, 2].min())
    return joints


def somewhere(chance: np.random.Generator, trouble: Trouble) -> World:
    """The camera stands 60 to 95 cm from the middle of the table and looks down by 38 to 65
    degrees."""
    focal = chance.uniform(480, 620)
    bends = chance.uniform((-0.17, -0.02, -0.001, -0.001), (0.1, 0.06, 0.001, 0.001))
    cx, cy = chance.normal((319.5, 239.5), 5)
    lens = Lens(640, 480, focal, focal, cx, cy, tuple(bends))
    distance, angle, side = chance.uniform((0.6, 38, -60), (0.95, 65, 60))
    return World(look(distance, angle, side, lens), chance, trouble)


def show_lens(world: World) -> list[Seen]:
    """Holds the sheet still in one pose after the other, until there are enough pictures."""
    chance, truth = world.chance, world.truth
    kept: list[Seen] = []
    while len(kept) < camera.ENOUGH:
        far, (x, y) = chance.uniform(0.33, 0.6), chance.uniform(-0.3, 0.3, 2)
        lean, side = np.radians(chance.uniform(-40, 40, 2))
        facing = frames.matrix(frames.from_rpy(math.pi + lean, side, 0))
        facing = facing @ turned(chance.uniform(-math.pi, math.pi))
        position = truth.position + truth.rotation @ [x * far, 0.75 * y * far, far]
        seen = see(world.show({"held": (position, truth.rotation @ facing)}))
        if seen and camera.advice(seen, seen, kept) is None:
            kept.append(seen)
    return kept


def lay_down(world: World, trouble: Trouble) -> tuple[Image, dict[str, Array]]:
    """Puts the sheet somewhere on the table and touches it: a picture, and the arm's joints."""
    chance = world.chance
    while True:
        x, y, turn = chance.uniform((0.2, -0.08, -math.pi), (0.27, 0.08, math.pi))
        seen = pixels(world.truth, page_corners("a4") @ turned(turn).T + (x, y, 0))
        points = np.array(list(POINTS.values())) @ turned(turn)[:2, :2].T * trouble.size + (x, y)
        if seen.min() < 5 or (seen > (634, 474)).any() or points[:, 0].min() < 0.07:
            continue  # the camera doesn't see all of it, or it lies too close to the arm
        way, slip = chance.uniform(0, math.tau, 6), chance.uniform(*trouble.hand, 6)
        points += np.column_stack([slip * np.cos(way), slip * np.sin(way)])
        try:
            joints = [hold(so101(), point, chance) for point in points]
        except OutOfReach:
            continue
        image = world.show({"flat": (np.array([x, y, 0]), turned(turn))})
        return image, dict(zip(POINTS, joints, strict=True))


@dataclass
class Score:
    """All in millimetres."""

    frame: list[float] = field(default_factory=list)  # points on the table, in the base frame
    miss: list[float] = field(default_factory=list)  # how far beside them the arm goes
    cubes: list[float] = field(default_factory=list)  # and beside cubes that `find` has found
    check: list[float] = field(default_factory=list)  # what the user is told in the end
    lost: int = 0  # cubes that `find` hasn't found

    def add(self, seed: int, trouble: Trouble) -> None:
        """Calibrates a camera, and then looks how well the arm knows where things are.

        All zero points are up to 3 degrees off. The things are 17 to 30 cm from the arm.
        """
        chance, kinematics = np.random.default_rng(seed), so101()
        home, world = kinematics.robot.home, somewhere(chance, trouble)
        zeros = np.radians(chance.uniform(-3, 3, len(home)))

        found = camera.lens(show_lens(world)).lens
        image, joints = lay_down(world, trouble)
        step = math.tau / 4096  # of the encoders
        read = {}
        for letter, there in joints.items():
            play = np.radians(chance.normal(0, trouble.play, len(home)))
            read[letter] = ((there - zeros + play) / step).round() * step
        touched = touch.fit(kinematics, {at: read[at] for at in read if at != CHECK})
        place = camera.in_base(found, camera.place(see(image), found), touched)
        tip = kinematics.tool(read[CHECK] + touched.shift).position
        self.check.append(1000 * math.dist(camera.locate(view(image, 0, place), CHECK), tip[:2]))

        # What the arm still has wrong. In the first joint, that turns the base frame with it.
        left = zeros - touched.shift
        tips = [kinematics.tool(home + turn * np.eye(len(home))[0]).position for turn in (0, 0.1)]
        clockwise = tips[0][0] * tips[1][1] < tips[0][1] * tips[1][0]
        base = turned(left[0] if clockwise else -left[0])[:2, :2]

        def miss(believed: Array, point: Array) -> list[float]:
            """How far from a point the arm ends up that wants to grasp something there."""
            down = frames.pointing_down(chance.uniform(-math.pi, math.pi))
            pose = Pose(position=(believed[0], believed[1], CUBE / 2), rotation=down)
            try:
                there = kinematics.reach(pose, home, tilt=math.radians(15), turn=math.pi)
            except OutOfReach:
                return []
            return [1000 * math.dist(kinematics.tool(there + left).position[:2], point)]

        places: dict[str, Array] = {}
        while len(places) < len(COLOURS):
            far, side = chance.uniform((0.17, -math.pi / 4), (0.3, math.pi / 4))
            point = far * np.array([math.cos(side), math.sin(side)])
            if all(math.dist(point, other) > 2 * CUBE for other in places.values()):
                places[COLOURS[len(places)]] = point
        cubes = {
            colour: (np.array([*point, CUBE / 2]), turned(chance.uniform(-1, 1)))
            for colour, point in places.items()
        }
        if trouble.focus != 1:
            world.renderer.close()
            lens = world.truth.lens
            lens = replace(lens, fx=trouble.focus * lens.fx, fy=trouble.focus * lens.fy)
            world = World(replace(world.truth, lens=lens), chance, trouble)
        after = view(world.show(cubes), 0, place)
        world.renderer.close()
        for colour, point in zip(COLOURS, places.values(), strict=True):
            spot = pixels(world.truth, np.array([[*point, 0]]))
            believed = camera.on_table(spot, after.lens, after.position, after.rotation)[0]
            self.frame.append(1000 * math.dist(believed, base @ point))
            self.miss += miss(believed, point)
            targets = find(after, Thing(colour, "cube"))
            self.lost += not targets
            for target in targets:
                self.cubes += miss(np.array(target.position[:2]), point)

    def __str__(self) -> str:
        parts = []
        for name in ("frame", "miss", "cubes", "check"):
            errors = getattr(self, name)
            middle, most = np.percentile(errors, [50, 95])
            parts.append(
                f"{name} {middle:.1f} (95%: {most:.1f}, worst of {len(errors)}: {max(errors):.1f})"
            )
        return ", ".join(parts) + f", not found: {self.lost}"


@pytest.mark.rendering
def test_the_arm_knows_where_things_are() -> None:
    """The target is 5 mm for half of the things and 8 mm for 95%. `measure` tries more setups."""
    score = Score()
    for seed in range(4):
        score.add(seed, Trouble())
    assert score.lost <= 1
    for errors in (score.frame, score.miss, score.cubes):
        assert np.percentile(errors, 50) < 4
        assert np.percentile(errors, 95) < 6
    assert max(score.check) < 6


# Where the arm works: 17 to 30 cm away, and up to 45 degrees to each side.
WORKS = np.array(
    [
        (far * math.cos(side), far * math.sin(side), 0)
        for far in (0.17, 0.21, 0.26, 0.3)
        for side in np.radians([-45, -25, 0, 25, 45])
    ]
)


def lie(world: World, low: tuple[float, ...], high: tuple[float, ...]) -> tuple[Array, Seen]:
    """Lays the sheet somewhere between these, where the camera can read it: x, y, the turn, and
    what is seen of it."""
    while True:
        spot = world.chance.uniform((*low, -math.pi), (*high, math.pi))
        if whole(world.truth, spot):
            seen = lying(world, spot)
            with contextlib.suppress(NotGoodEnough):
                camera.place(seen, world.truth.lens)
                assert seen
                return spot, seen


def whole(here: View, spot: Array) -> bool:
    page = pixels(here, page_corners("a4") @ turned(spot[2]).T + (*spot[:2], 0))
    return bool(page.min() > 5 and (page < (634, 474)).all())


def lying(world: World, spot: Array) -> Seen | None:
    return see(world.show({"flat": (np.array([*spot[:2], 0]), turned(spot[2]))}))


def carried(here: View, far: float, spot: Array, chance: np.random.Generator) -> View | None:
    """The same camera, after someone has carried it `far` metres and aimed it at the table again,
    not very exactly. None if it can't see the whole sheet from anywhere there."""
    for _ in range(500):
        way = chance.normal(size=3)
        position = here.position + far * way / np.linalg.norm(way)
        ahead = np.array([*chance.normal((0.2, 0), 0.03), 0]) - position
        ahead /= np.linalg.norm(ahead)
        right = np.cross(ahead, (0, 0, 1))
        right /= np.linalg.norm(right)
        rotation = np.column_stack([right, np.cross(ahead, right), ahead])
        rotation = rotation @ turned(chance.normal(0, math.radians(4)))
        there = replace(here, position=position, rotation=rotation)
        if -ahead[2] > math.sin(math.radians(30)) and whole(there, spot):
            return there
    return None


@dataclass
class Moves:
    """What comes out if the sheet stays on the table and the camera is moved, or the other way
    round. The errors are in millimetres on the table, where the arm works."""

    before: list[float] = field(default_factory=list)
    after: dict[int, list[float]] = field(default_factory=dict)  # for each way in centimetres
    sheet: list[float] = field(default_factory=list)  # how far off a sheet is that was moved
    said: Counter[str] = field(default_factory=Counter)

    def add(self, seed: int) -> None:
        """The touches are perfect here, because their errors stay the same after a move."""
        chance = np.random.default_rng(seed)
        world = somewhere(chance, Trouble())
        found, here = camera.lens(show_lens(world)).lens, world.truth
        spot, seen = lie(world, (0.2, -0.08), (0.27, 0.08))
        touched = touch.Touched((spot[0], spot[1]), spot[2], np.zeros(5), {"A": 1})
        place = camera.in_base(found, camera.place(seen, found), touched)
        self.before += self._off(place, here)
        anywhere = (0.05, -0.35), (0.45, 0.35)
        while place.sheet is None:
            spot, seen = lie(world, *anywhere)
            with contextlib.suppress(NotGoodEnough):
                kept = [seen, *(lying(world, spot) for _ in range(camera.SOME - 1))]
                place = camera.remember(kept, place)
        for _ in range(5):
            self._look("nothing was moved", lying(world, spot), place)
        for far in (5, 10, 20, 40):
            if there := carried(here, far / 100, spot, chance):
                world.stand(there)
                if moved := self._look(f"camera moved {far} cm", lying(world, spot), place):
                    self.after.setdefault(far, []).extend(self._off(moved.camera, there))
        world.stand(here)
        for _ in range(3):
            spot, seen = lie(world, *anywhere)
            moved = self._look("sheet moved", seen, place)
            if moved and moved.sheet and moved.sheet.sheet:
                there_mm = moved.sheet.sheet.position_mm
                self.sheet.append(math.dist(there_mm, 1000 * spot[:2]))
        world.renderer.close()

    def _look(self, what: str, seen: Seen | None, place: CameraPlace) -> camera.Moved | None:
        try:
            moved = camera.moved(seen, place)
        except NotGoodEnough as error:
            self.said[f"{what}: {type(error).__name__}"] += 1
            return None
        which = "either of them" if moved and moved.sheet else "the camera" if moved else "nothing"
        self.said[f"{what}: {which}"] += 1
        return moved

    @staticmethod
    def _off(place: CameraPlace, truth: View) -> list[float]:
        here = view(np.zeros((1, 1, 3), np.uint8), 0, place)
        spots = pixels(truth, WORKS)
        believed = camera.on_table(spots, here.lens, here.position, here.rotation)
        errors: list[float] = (1000 * np.linalg.norm(believed - WORKS[:, :2], axis=1)).tolist()
        return errors

    def __str__(self) -> str:
        lists = {"before": self.before, "a moved sheet": self.sheet}
        lists |= {f"camera moved {far} cm": errors for far, errors in self.after.items()}
        lines = []
        for name, errors in lists.items():
            middle, most = np.percentile(errors, [50, 95])
            lines.append(
                f"{name}: {middle:.1f} (95%: {most:.1f}, worst of {len(errors)}: {max(errors):.1f})"
            )
        return "\n".join([*lines, *(f"{what}, {n} times" for what, n in sorted(self.said.items()))])


@pytest.mark.rendering
def test_a_camera_that_was_moved_finds_its_place_again() -> None:
    """`measure` tries more setups."""
    moves = Moves()
    for seed in range(3):
        moves.add(seed)
    after = np.concatenate(list(moves.after.values()))
    assert np.percentile(after, 50) < 1
    assert np.percentile(after, 95) < 3
    # A picture may be too bad to say anything, but no answer is wrong.
    said = {what for what in moves.said if not what.endswith("NotSeen")}
    assert "nothing was moved: nothing" in said
    assert {what for what in said if "nothing" in what} == {"nothing was moved: nothing"}
    assert {what for what in said if "sheet" in what} == {"sheet moved: either of them"}


def cubes_and_the_sheet(seed: int) -> Counter[str]:
    """How many of six cubes `find` finds while the sheet lies on the same table."""
    chance = np.random.default_rng(seed)
    world, found = somewhere(chance, Trouble()), Counter[str]()
    spot, _ = lie(world, (0.05, -0.35), (0.45, 0.35))
    things = {"flat": (np.array([*spot[:2], 0]), turned(spot[2]))}
    away = dict[Colour, float]()  # from the edge of the sheet, in metres
    (left, top, _), _, (right, low, _), _ = page_corners("a4")
    while len(away) < len(COLOURS):
        far, side = chance.uniform((0.17, -math.pi / 4), (0.3, math.pi / 4))
        point = np.array([far * math.cos(side), far * math.sin(side), CUBE / 2])
        if all(math.dist(point, things[other][0]) > 2 * CUBE for other in away):
            colour = COLOURS[len(away)]
            things[colour] = point, turned(chance.uniform(-1, 1))
            x, y = (point[:2] - spot[:2]) @ turned(spot[2])[:2, :2]
            away[colour] = math.hypot(max(left - x, x - right, 0), max(low - y, y - top, 0))
    here = replace(world.truth, image=world.show(things))
    for colour, distance in away.items():
        where = "beside" if distance > CUBE else "on or touching"
        is_there = len(find(here, Thing(colour, "cube"))) == 1
        found[f"{where}, {'found' if is_there else 'lost'}"] += 1
    world.renderer.close()
    return found


@pytest.mark.rendering
def test_a_sheet_beside_things_does_not_hide_them() -> None:
    found = sum((cubes_and_the_sheet(seed) for seed in range(4)), Counter[str]())
    assert found["beside, found"] > 5
    assert not found["beside, lost"]


@pytest.mark.rendering
def test_two_sheets_are_never_mixed_up() -> None:
    world = World(look(), np.random.default_rng(0), Trouble(bend=0))
    spots = {"flat": np.array([0.2, -0.14, 0.3]), "held": np.array([0.2, 0.14, 1.9])}
    both = {name: (np.array([x, y, 0]), turned(turn)) for name, (x, y, turn) in spots.items()}
    assert lying(world, spots["flat"])
    assert see(world.show(both)) is None
    # If one of them is hidden, the other one looks like a sheet that was moved.
    hidden = world.show(both)
    hidden[:, :340] = 90
    seen = see(hidden)
    assert seen
    there = camera.on_table(seen.pixels, LENS, world.truth.position, world.truth.rotation)
    x, y, _ = touch.lay(seen.corners, there)
    assert (x, abs(y)) == pytest.approx((0.2, 0.14), abs=0.003)


def measure(seeds: Sequence[int]) -> None:
    print(
        "In mm: how far off points on the table are in the arm's base frame, how far beside them "
        "the arm goes,\nhow far beside cubes that `find` has found, and what the check says."
    )
    for name, trouble in {
        "usual": Trouble(),
        "sheet bent by 5 mm for the lens": Trouble(bend=0.005),
        "touches 3 to 4 mm off": Trouble(hand=(0.003, 0.004)),
        "0.3 degrees of play in the joints": Trouble(play=0.3),
        "sheet printed at 98%": Trouble(size=0.98),
        "sheet printed at 94%": Trouble(size=0.94),
        "1% other focal length after the calibration": Trouble(focus=1.01),
    }.items():
        score, refused = Score(), []
        for seed in seeds:
            try:
                score.add(seed, trouble)
            except NotGoodEnough as error:
                refused.append(f"\n  refused seed {seed}: {error}")
        print(f"{name}: {score}", *refused, flush=True)

    moves = Moves()
    for seed in seeds:
        moves.add(seed)
    print(f"In mm, after the camera or the sheet was moved:\n{moves}", flush=True)
    found = sum((cubes_and_the_sheet(seed) for seed in seeds), Counter[str]())
    print(f"Cubes while the sheet is on the table: {dict(sorted(found.items()))}", flush=True)

    print("The corners of a blank A4 sheet, with a joint that counts backwards:")
    for joint, each in enumerate(so101().robot.profile.joints):
        print(f"{each.name}: {Counter(blank_sheet(seed, joint) for seed in seeds)}", flush=True)
    print(f"none: {Counter(blank_sheet(seed, None) for seed in seeds)}")


if __name__ == "__main__":
    count, first = (int(word) for word in sys.argv[1:])
    measure(range(first, first + count))
