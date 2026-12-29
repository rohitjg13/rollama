"""How well things are found, in pictures drawn right here and in pictures from a renderer.

`uv run python tests/test_perception.py 300 5000` measures it in 300 random scenes, starting with
seed 5000, and prints the result.
"""

import colorsys
import itertools
import math
import sys
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field, replace

import cv2
import mujoco
import numpy as np
import pytest

from conftest import SKETCH
from ropaca import frames
from ropaca.objects import COLOURS, SHAPES, Colour, Shape, Thing
from ropaca.perception import find, pictures
from ropaca.protocol import Target, sized
from ropaca.robot import Robot
from ropaca.types import Array, Lens, View

# 45 degrees from the bottom of the picture to the top.
LENS = Lens(640, 480, 579.4, 579.4, 319.5, 239.5)

EVERYTHING = [Thing(colour, shape) for colour in COLOURS for shape in SHAPES]

# Degrees of hue for which at least half of the people in the xkcd colour survey use this name.
HUES: dict[Colour, tuple[float, float]] = {
    "red": (345, 370),
    "orange": (15, 38),
    "yellow": (49, 62),
    "green": (70, 157),
    "blue": (186, 257),
    "purple": (264, 294),
}
TABLES = {
    "white": (0.93, 0.93, 0.92),
    "grey": (0.50, 0.50, 0.50),
    "black": (0.07, 0.07, 0.08),
    "light wood": (0.87, 0.70, 0.50),
    "dark wood": (0.38, 0.24, 0.15),
}

BOX = np.array(list(itertools.product((-0.5, 0.5), repeat=3)))
ROUND, DOWN = (
    grid.ravel() for grid in np.meshgrid(np.linspace(0, 2 * np.pi, 73), np.linspace(0, np.pi, 37))
)
BALL = 0.5 * np.column_stack(
    [np.sin(DOWN) * np.cos(ROUND), np.sin(DOWN) * np.sin(ROUND), np.cos(DOWN)]
)
RING = np.linspace(0, 2 * np.pi, 73)
DISC = 0.5 * np.array([(np.cos(a), np.sin(a), end) for end in (-1, 1) for a in RING])


def thing(
    colour: Colour, shape: Shape, x: float, y: float, size: float = 0.03, turn: float = 0
) -> Target:
    turn = 0 if shape in ("ball", "button") else turn
    sides = sized(shape, size)
    position = x, y, sides[2] / 2
    return Target(colour=colour, shape=shape, position=position, size=sides, turn=turn)


def look(distance: float = 0.75, angle: float = 50, side: float = 0, lens: Lens = LENS) -> View:
    """A black picture from a camera that looks down at the table. From side 0, it faces the arm."""
    up, around = math.radians(angle), math.radians(side)
    back = np.array(
        [math.cos(up) * math.cos(around), math.cos(up) * math.sin(around), math.sin(up)]
    )
    right = np.array([-math.sin(around), math.cos(around), 0])
    rotation = np.column_stack([right, np.cross(right, back), -back])
    black = np.zeros((lens.height, lens.width, 3), np.uint8)
    return View(black, 0, lens, np.array([0.2, 0, 0]) + distance * back, rotation)


def surface(item: Target) -> Array:
    """The corners of a box, or a great many points on something round."""
    points = {"ball": BALL, "button": DISC}.get(item.shape, BOX) * item.size
    there: Array = points @ frames.matrix(frames.from_rpy(0, 0, item.turn)).T + item.position
    return there


def pixels(view: View, points: Array) -> Array:
    lens = view.lens
    matrix = np.array([[lens.fx, 0, lens.cx], [0, lens.fy, lens.cy], [0, 0, 1]])
    there, still = (points - view.position) @ view.rotation, np.zeros(3)
    seen, _ = cv2.projectPoints(there, still, still, matrix, np.array(lens.distortion))
    return seen[:, 0].astype(float)


def draw(view: View, things: Sequence[Target], table: str = "white", light: float = 1) -> View:
    """What this camera sees, without a renderer. There are no shadows."""
    fine = 4  # drawn this much larger, so that the edges come out smooth
    height, width = view.image.shape[:2]
    canvas = np.empty((height * fine, width * fine, 3), np.uint8)
    canvas[:] = np.array(TABLES[table]) * 255
    # What is nearer hides what is behind it.
    for item in sorted(things, key=lambda item: -math.dist(item.position, view.position)):
        paint = np.array(colorsys.hsv_to_rgb(sum(HUES[item.colour]) / 720 % 1, 0.85, 0.85)) * 255
        points = surface(item)
        sides = [(points, 1.0)]
        if item.shape == "button":
            sides = [(points, 0.7), (points[len(RING) :], 1.0)]
        elif item.shape != "ball":
            sides = [
                (points[BOX[:, axis] == end], bright)
                for axis, bright in enumerate((0.5, 0.7, 1.0))
                for end in (-0.5, 0.5)
            ]
        for corners, bright in sides:
            middle = corners.mean(axis=0)
            faces_us = (view.position - middle) @ (middle - item.position) > 0
            if item.shape in ("ball", "button") or faces_us:
                seen = (pixels(view, corners) + 0.5) * fine - 0.5
                hull = cv2.convexHull(seen.round().astype(np.int32))
                cv2.fillConvexPoly(canvas, hull, (paint * bright).tolist())
    small = cv2.resize(canvas, (width, height), interpolation=cv2.INTER_AREA)
    noise = np.random.default_rng(0).normal(0, 3, small.shape)
    return replace(view, image=np.clip(small * light + noise, 0, 255).astype(np.uint8))


@dataclass
class Score:
    """What `find` said about some pictures, compared with what is really there."""

    clear: int = 0  # things that the camera sees completely, with nothing like them beside them
    missed: list[Target] = field(default_factory=list)  # of these
    false: list[Target] = field(default_factory=list)  # nothing like it is there
    centre: list[float] = field(default_factory=list)  # millimetres off
    turn: list[float] = field(default_factory=list)  # degrees off

    def add(self, view: View, things: Sequence[Target], clear: Sequence[Target]) -> None:
        left = list(things)
        for wanted in EVERYTHING:
            for found in find(view, wanted):
                near = [
                    item
                    for item in left
                    if (item.colour, item.shape) == wanted
                    and math.dist(item.position, found.position) < 0.03
                ]
                if not near:
                    self.false.append(found)
                    continue
                real = min(near, key=lambda item: math.dist(item.position, found.position))
                left.remove(real)
                self.centre.append(1000 * math.dist(real.position, found.position))
                # A cube looks the same again after a quarter of a turn, a block after half of one.
                again = {"cube": 90, "block": 180}.get(real.shape, 1e9)
                turn = math.degrees(found.turn - real.turn)
                self.turn.append(abs(turn - again * round(turn / again)))
        self.clear += len(clear)
        self.missed += [item for item in left if item in clear]

    def __str__(self) -> str:
        centre, turn = np.percentile(self.centre, [50, 95]), np.percentile(self.turn, [50, 95])
        return (
            f"found {1 - len(self.missed) / self.clear:.1%} of {self.clear}, "
            f"centre {centre[0]:.2f} mm (95%: {centre[1]:.2f}), "
            f"turn {turn[0]:.2f} degrees (95%: {turn[1]:.2f}), false {len(self.false)}"
        )


# --- Drawn pictures, which every computer can make ---------------------------------------------


def six(shift: int) -> list[Target]:
    """One thing of every colour. With every shift, every colour has had every shape."""
    return [
        thing(
            colour,
            SHAPES[(i + shift) % len(SHAPES)],
            0.15 + 0.12 * (i // 3),
            0.13 * (i % 3 - 1),
            0.022 + 0.004 * i,
            0.3 * i - 0.7,
        )
        for i, colour in enumerate(COLOURS)
    ]


def check(view: View, things: Sequence[Target]) -> None:
    score = Score()
    score.add(view, things, things)
    assert (score.missed, score.false) == ([], [])
    assert max(score.centre, default=0) < 2
    assert max(score.turn, default=0) < 3


@pytest.mark.parametrize("shift", range(len(SHAPES)))
def test_every_colour_and_shape_and_nothing_that_is_not_there(shift: int) -> None:
    check(draw(look(), six(shift)), six(shift))


@pytest.mark.parametrize("light", [0.4, 0.8, 1.3])
def test_from_dim_to_overexposed(light: float) -> None:
    check(draw(look(), six(1), light=light), six(1))


def test_a_hole_in_a_yellow_arm_is_not_an_orange_cube() -> None:
    """The rim of the hole is orange, if there is wood behind it."""
    view = draw(look(), [], "dark wood")
    wood = np.median(view.image, axis=(0, 1)).tolist()
    corners = pixels(view, surface(thing("orange", "cube", 0.2, 0, 0.03, 0.4)))
    middle = int(corners[:, 1].mean())
    view.image[middle - 30 : middle + 30] = 180, 155, 30
    hole = cv2.convexHull((16 * corners).round().astype(np.int32))
    cv2.fillConvexPoly(view.image, hole, wood, cv2.LINE_AA, shift=4)
    assert find(view, Thing("orange", "cube")) == []


def out_of_focus(view: View) -> View:
    return replace(view, image=cv2.GaussianBlur(view.image, (0, 0), 1).astype(np.uint8))


def test_pure_red_on_wood_is_not_orange(monkeypatch: pytest.MonkeyPatch) -> None:
    """It fades into the wood through orange, and its hue is just below 360 or just above 0."""
    monkeypatch.setitem(HUES, "red", (359, 360))
    things = [thing("red", SHAPES[i], 0.2, 0.1 * i - 0.1, 0.02, 0.4) for i in range(3)]
    check(out_of_focus(draw(look(), things, "light wood")), things)


def test_a_small_cube_is_not_a_ball() -> None:
    """Seen over a corner, from far away and out of focus, it looks nearly round."""
    view = draw(look(1.1, 35), [thing("red", "cube", 0.2, 0, 0.015, math.pi / 4)])
    assert find(out_of_focus(view), Thing("red", "ball")) == []


def test_a_lens_that_bends_straight_lines() -> None:
    lens = replace(LENS, distortion=(-0.3, 0.1, 0.001, -0.001))
    check(draw(look(lens=lens), six(2)), six(2))


@pytest.mark.parametrize("table", TABLES)
def test_an_empty_table(table: str) -> None:
    check(draw(look(), [], table), [])


def test_a_camera_that_sees_no_table() -> None:
    check(look(), [])  # the lens cap is on
    check(replace(draw(look(), six(0)), rotation=np.eye(3)), [])  # it looks straight up


def test_two_of_the_same_come_nearest_first() -> None:
    far, near = thing("red", "cube", 0.30, 0.05), thing("red", "cube", 0.17, -0.06, 0.04)
    found = find(draw(look(), [far, near]), Thing("red", "cube"))
    assert [target.size[0] for target in found] == pytest.approx([0.04, 0.03], abs=0.001)


@pytest.mark.parametrize("shape", SHAPES)
def test_what_the_camera_sees_only_partly_is_left_out(shape: Shape) -> None:
    """A guess from a part of the outline would be off by a lot."""
    item = thing("blue", shape, 0.2, 0, 0.04, 0.4)
    view = draw(look(), [item])
    assert len(find(view, Thing("blue", shape))) == 1
    left, right = (int(end(pixels(view, surface(item))[:, 0])) for end in (min, max))
    for column in (left + 4, (left + right) // 2, right - 6):
        hidden = view.image.copy()
        hidden[:, column - 100 : column] = 90
        lens = replace(view.lens, width=640 - column, cx=view.lens.cx - column)
        for part in (
            replace(view, image=hidden),
            replace(view, image=view.image[:, column:], lens=lens),
        ):
            assert not any(find(part, Thing("blue", other)) for other in SHAPES)


# --- Things of one colour that look like one patch -----------------------------------------------


def reds(view: View) -> list[Target]:
    return [found for shape in SHAPES for found in find(view, Thing("red", shape))]


def are(found: Sequence[Target], things: Sequence[Target]) -> bool:
    """Whether each of the first is one of the second, and none is there twice."""
    left = list(things)
    for one in found:
        real = [
            item
            for item in left
            if item.shape == one.shape and math.dist(item.position, one.position) < 0.003
        ]
        if not real:
            return False
        left.remove(real[0])
    return True


def red_pair(shape: Shape, apart: float, way: float, turn: float) -> list[Target]:
    """Something, and a cube that is this far away from it and further from the camera."""
    x, y = apart * math.cos(math.radians(way)), apart * math.sin(math.radians(way))
    size = 0.03 if shape == "button" else 0.024
    return [
        thing("red", shape, 0.22, 0, size, turn),
        thing("red", "cube", 0.22 - x, y, 0.024, 1 - turn),
    ]


@pytest.mark.parametrize("light", [0.5, 1, 1.3])
@pytest.mark.parametrize("camera", [(0.6, 50), (0.9, 65), (1.2, 50)])
def test_cubes_behind_each_other_are_told_apart(camera: tuple[float, float], light: float) -> None:
    for apart, way, turn in ((0.046, -30, 0.7), (0.046, 0, 0.3), (0.055, 30, 0.7)):
        cubes, view = red_pair("cube", apart, way, turn), look(*camera)
        found = reds(draw(view, cubes, light=light))
        assert len(found) == 2
        assert are(found, cubes)
        for cube in cubes:
            found = reds(draw(view, [cube], light=light))
            assert len(found) == 1
            assert are(found, [cube])


@pytest.mark.parametrize("shape", SHAPES)
def test_what_is_too_close_together_is_left_out_and_not_guessed(shape: Shape) -> None:
    for apart, way, angle in itertools.product((0.036, 0.042, 0.05), (-20, 20), (35, 50, 65)):
        things = red_pair(shape, apart, way, 0.5)
        assert are(reds(draw(look(0.8, angle), things)), things)


def test_a_block_with_a_thin_cable_in_front_of_it_is_never_a_cube() -> None:
    """Half of a block looks exactly like a cube. That still happens if the cable is more than two
    pixels wide, because then nothing shows that both halves belong together."""
    for turn, distance in ((1.5, 0.6), (1.5, 0.9), (0.6, 0.6)):
        block, view = thing("red", "block", 0.2, 0, 0.03, turn), look(distance)
        picture = draw(view, [block])
        x, y = pixels(view, surface(block)).mean(axis=0).astype(int).tolist()
        for aside, end in itertools.product(range(-6, 7, 2), (0, 60)):
            image, there = picture.image.copy(), x + aside
            cv2.line(image, (there, y - 60), (there, y + end), (60, 60, 60), 2)
            assert are(reds(replace(view, image=image)), [block])


def test_a_cube_on_top_of_another_is_not_taken_for_one_behind_it() -> None:
    """From the front, it looks like a slightly larger one that stands further back."""
    for turn, aside, angle in itertools.product((0, 0.4, 0.8), (-0.004, 0.004), (35, 50, 65)):
        lower = thing("red", "cube", 0.2, 0, 0.024, 0.2)
        upper = thing("red", "cube", 0.2 + aside, aside, 0.022, turn)
        upper = upper.model_copy(update={"position": (*upper.position[:2], 0.035)})
        assert are(reds(draw(look(0.6, angle), [lower, upper])), [lower])


def test_only_a_patch_with_a_waist_has_parts() -> None:
    chance = np.random.default_rng(2)
    for _ in range(200):
        corners = 40 + chance.uniform(8, 30) * chance.normal(size=(12, 2)).clip(-1, 1)
        hull = cv2.convexHull((16 * corners).round().astype(np.int32))
        patch = cv2.fillConvexPoly(np.zeros((80, 80), np.uint8), hull, 1, shift=4) > 0
        assert list(pictures.pieces(patch)) == []
    three = np.zeros((40, 100), np.uint8)
    for x in (20, 50, 80):
        cv2.circle(three, (x, 20), 16, 1, -1)
    parts = list(pictures.pieces(three > 0))
    assert len(parts) == 3
    again = np.zeros_like(three)
    for left, top, part in parts:
        height, width = part.shape
        again[top : top + height, left : left + width] += part
    assert (again == three).all()  # nothing is lost, and nothing is in two of them


# --- The same as OpenCV does ---------------------------------------------------------------------


def test_the_parts_agree_with_opencv() -> None:
    view = draw(look(), six(0), "light wood")
    image = view.image.astype(np.float32)
    smooth = cv2.GaussianBlur(image, (0, 0), 0.8)
    planes = pictures.blur(image.transpose(2, 0, 1))
    assert planes.transpose(1, 2, 0) == pytest.approx(smooth, abs=0.01)
    hue, strength, _ = cv2.split(cv2.cvtColor(smooth, cv2.COLOR_RGB2HSV))
    assert pictures.saturation(planes) == pytest.approx(strength, abs=1e-3)
    away = abs(pictures.hue(planes) - hue)[strength > 0.1]
    assert np.minimum(away, 360 - away).max() < 0.02

    spots = np.random.default_rng(1).uniform(-5, 645, (50, 4, 2))
    x, y = np.moveaxis(spots.astype(np.float32), 2, 0)
    colours = cv2.remap(image, x, y, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
    assert pictures.sample(image, spots) == pytest.approx(colours, abs=4)  # it rounds more

    lens = replace(LENS, distortion=(-0.3, 0.1, 0.001, -0.001, 0.02))
    matrix = np.array([[lens.fx, 0, lens.cx], [0, lens.fy, lens.cy], [0, 0, 1]])
    ends = np.array([[0, 0], [639, 0], [0, 479], [639, 479], [300, 200.0]])
    straight = cv2.undistortPoints(ends[:, None], matrix, np.array(lens.distortion))[:, 0]
    assert pictures.straighten(ends, lens) == pytest.approx(straight, abs=1e-3)


@pytest.mark.parametrize("seed", range(5))
def test_the_patches_agree_with_opencv(seed: int) -> None:
    noise = np.random.default_rng(seed).normal(size=(120, 160))
    mask = cv2.GaussianBlur(noise, (0, 0), 1 + seed) > 0
    count, names, boxes, _ = cv2.connectedComponentsWithStats(mask.astype(np.uint8))
    large = {tuple(box[:4]): name for name, box in enumerate(boxes[1:], 1) if box[4] >= 20}
    found = list(pictures.patches(mask, smallest=20))
    assert count > 1
    assert len(found) == len(large)
    for left, top, patch in found:
        height, width = patch.shape
        name = large[left, top, width, height]
        assert (patch == (names == name)[top : top + height, left : left + width]).all()
        corners = cv2.convexHull(np.argwhere(patch)[:, ::-1].astype(np.int32))
        hull = pictures.hull(patch)
        assert {tuple(corner) for corner in hull} == {tuple(corner) for corner in corners[:, 0]}
        assert pictures.hull_area(hull) == cv2.contourArea(corners)
        filled = cv2.fillConvexPoly(np.zeros(patch.shape, np.uint8), corners, 1) > 0
        assert (
            pictures.within(hull, patch.shape) <= filled
        ).all()  # it adds a pixel here and there
        assert pictures.area(patch) <= pictures.hull_area(hull)


# --- Rendered pictures -------------------------------------------------------------------------


def scatter(chance: np.random.Generator) -> list[Target]:
    """Up to six things where a small arm can reach them, at least 3 mm apart."""

    def radius(item: Target) -> float:
        return math.hypot(*item.size[:2]) / 2

    things: list[Target] = []
    for _ in range(chance.integers(1, 7)):
        colour, shape = EVERYTHING[chance.integers(len(EVERYTHING))]
        far, side = chance.uniform(0.12, 0.35), chance.uniform(-math.pi / 4, math.pi / 4)
        item = thing(
            colour,
            shape,
            far * math.cos(side),
            far * math.sin(side),
            chance.uniform(
                0.025 if shape == "button" else 0.015, 0.04 if shape == "block" else 0.06
            ),
            chance.uniform(-math.pi / 2, math.pi / 2),
        )
        if all(
            math.dist(item.position[:2], other.position[:2]) - radius(item) - radius(other) > 0.003
            for other in things
        ):
            things.append(item)
    return things


def render(
    seed: int, robot: Robot, camera: View | None = None
) -> tuple[View, list[Target], list[Target]]:
    """A random scene: a picture of it, what lies on the table, and what of that is in full view.

    In every other scene the arm has one of the six colours too, except for a few black parts.
    """
    chance = np.random.default_rng(seed)
    things = scatter(chance)
    bright = chance.uniform(0.6, 1.3)
    ambient, front = chance.uniform(0.3, 0.6), chance.uniform(0, 0.25)

    def paint(colour: Colour) -> Array:
        # Pale or dark reds, oranges and yellows have names of their own, such as pink and brown.
        palest, darkest = (0.75, 0.65) if colour in ("red", "orange", "yellow") else (0.6, 0.5)
        hue, value = chance.uniform(*HUES[colour]) % 360 / 360, chance.uniform(darkest, 0.95)
        value /= max(bright, 1)
        return np.array(colorsys.hsv_to_rgb(hue, chance.uniform(palest, 1), value))

    scene = mujoco.MjSpec()
    name = list(TABLES)[seed % len(TABLES)]
    table = np.full((256, 256, 3), TABLES[name])
    if "wood" in name:
        grain = cv2.GaussianBlur(chance.normal(size=(256, 256)), (0, 0), sigmaX=15, sigmaY=1)
        table *= 1 + 0.2 * (grain / abs(grain).max())[..., None]
    picture = scene.add_texture(
        name="table", type=mujoco.mjtTexture.mjTEXTURE_2D, width=256, height=256, nchannel=3
    )
    picture.data = (np.clip(table, 0, 1) * 255).astype(np.uint8).tobytes()
    top = scene.add_material(name="table", specular=0.2, shininess=0.3)
    top.textures[mujoco.mjtTextureRole.mjTEXROLE_RGB] = "table"

    world, geom = scene.worldbody, mujoco.mjtGeom
    world.add_geom(
        name="table",
        type=geom.mjGEOM_BOX,
        size=(0.55, 0.65, 0.02),
        pos=(0.2, 0, -0.02),
        material="table",
    )
    world.add_geom(
        type=geom.mjGEOM_PLANE, size=(5, 5, 0.1), pos=(0, 0, -0.75), rgba=(0.45, 0.42, 0.40, 1)
    )
    for i, item in enumerate(things):
        scene.add_material(
            name=f"thing {i}",
            rgba=(*paint(item.colour), 1),
            specular=chance.uniform(0, 0.6),
            shininess=chance.uniform(0.1, 0.9),
        )
        world.add_geom(
            name=f"thing {i}",
            type={"ball": geom.mjGEOM_SPHERE, "button": geom.mjGEOM_CYLINDER}.get(
                item.shape, geom.mjGEOM_BOX
            ),
            size=np.array(item.size)[[0, 2, 1] if item.shape == "button" else [0, 1, 2]] / 2,
            pos=item.position,
            quat=frames.from_rpy(0, 0, item.turn),
            material=f"thing {i}",
        )
    around, down = chance.uniform(-math.pi, math.pi), math.radians(chance.uniform(35, 85))
    world.add_light(
        type=mujoco.mjtLightType.mjLIGHT_DIRECTIONAL,
        pos=(0.2, 0, 1.5),
        dir=(math.cos(around) / math.tan(down), math.sin(around) / math.tan(down), -1),
        diffuse=[bright * (1 - ambient - front)] * 3,
        castshadow=chance.random() < 0.85,
    )
    scene.visual.headlight.ambient[:] = bright * ambient
    scene.visual.headlight.diffuse[:] = bright * front
    view = camera or look(
        chance.uniform(0.45, 1.2), chance.uniform(25, 75), chance.uniform(-180, 180)
    )
    world.add_camera(
        name="camera",
        pos=view.position,
        # MuJoCo's cameras look along their own -z, with +y up.
        quat=frames.quaternion(view.rotation @ np.diag([1, -1, -1])),
        fovy=45,
    )
    robot.add_to(scene)
    model = scene.compile()
    data = mujoco.MjData(model)

    arm = np.flatnonzero(model.geom_bodyid)
    painted = COLOURS[seed // 2 % len(COLOURS)] if seed % 2 else None
    if painted:
        model.geom_rgba[arm, :3] = paint(painted) * (chance.random(len(arm)) > 0.3)[:, None]
    while True:  # any posture that keeps the arm above the table
        joints = 0.8 * chance.uniform(robot.limits[:, 0], robot.limits[:, 1])
        data.qpos[:] = robot.qpos(joints, chance.uniform(0, 1))
        mujoco.mj_forward(model, data)
        if (data.geom_xpos[arm[1:], 2] - model.geom_rbound[arm[1:]]).min() > 0.02:
            break

    with mujoco.Renderer(model, view.lens.height, view.lens.width) as renderer:
        renderer.update_scene(data, "camera")
        image = renderer.render().astype(float)
        renderer.enable_segmentation_rendering()
        renderer.update_scene(data, "camera")
        shown = renderer.render()
    parts = np.where(shown[..., 1] == mujoco.mjtObj.mjOBJ_GEOM, shown[..., 0], -1)
    colours: dict[int, Colour | None] = dict.fromkeys(arm, painted)
    colours |= {model.geom(f"thing {i}").id: item.colour for i, item in enumerate(things)}

    clear = []
    for i, item in enumerate(things):
        mine = parts == model.geom(f"thing {i}").id
        hull = cv2.convexHull(pixels(view, surface(item)).round().astype(np.int32))
        left, high, width, height = cv2.boundingRect(hull)
        body = cv2.fillConvexPoly(np.zeros(mine.shape, np.uint8), hull, 1)
        beside = (cv2.dilate(body, np.ones((7, 7))) > 0) & ~mine
        if (
            min(left, high) > 3
            and left + width < view.lens.width - 3
            and high + height < view.lens.height - 3
            and mine[cv2.erode(body, np.ones((3, 3))) > 0].all()
            and item.colour not in {colours.get(part) for part in np.unique(parts[beside])}
        ):
            clear.append(item)
    noise = chance.normal(0, chance.uniform(2, 6), image.shape)
    picture = np.clip(image + noise, 0, 255).astype(np.uint8)
    return replace(view, image=picture), things, clear


def moved(view: View, seed: int) -> View:
    """The same picture from a camera that isn't quite where it is said to be."""
    chance = np.random.default_rng(seed)
    turned = frames.matrix(frames.from_rpy(*chance.normal(0, math.radians(0.15), 3)))
    return replace(
        view,
        position=view.position + chance.normal(0, 0.001, 3),
        rotation=turned @ view.rotation,
    )


@pytest.mark.rendering
def test_random_scenes(sketch: Robot) -> None:
    """Every table, light, camera, arm posture and arm colour, with noise in the picture."""
    score = Score()
    for seed in range(20):
        score.add(*render(seed, sketch))
    assert score.false == []
    assert score.clear > 60
    assert len(score.missed) < 0.05 * score.clear
    assert np.percentile(score.centre, 50) < 0.5
    assert np.percentile(score.centre, 95) < 2
    assert np.percentile(score.turn, 95) < 2


@pytest.mark.rendering
def test_a_camera_that_is_not_quite_where_we_think(sketch: Robot) -> None:
    """The target: 5 mm for half of the things, and 8 mm for 95%. A missed one counts as wrong."""
    off = []
    for seed in range(100, 112):
        view, _, clear = render(seed, sketch, look())
        for item in clear:
            found = find(moved(view, seed), Thing(item.colour, item.shape))
            places = [math.dist(item.position, target.position) for target in found]
            off.append(1000 * min(places, default=math.inf))
    assert len(off) > 25
    assert np.percentile(off, 50) < 5
    assert np.percentile(off, 95) < 8


def measure(seeds: Iterable[int]) -> None:
    robot = Robot.load(SKETCH)
    exact, off, usual, own_colour = Score(), Score(), Score(), Score()
    for seed in seeds:
        view, things, clear = render(seed, robot)
        exact.add(view, things, clear)
        if seed % 2:
            own_colour.add(view, things, clear)
        off.add(moved(view, seed), things, clear)
        view, things, clear = render(seed, robot, look())
        usual.add(moved(view, seed), things, clear)
    print("camera anywhere, place known exactly:", exact)
    print("  of these, with an arm in one of the six colours:", own_colour)
    print("camera anywhere, place slightly wrong:", off)
    print("camera ahead of the arm, place slightly wrong:", usual)


if __name__ == "__main__":
    count, first = (int(word) for word in sys.argv[1:])
    measure(range(first, first + count))


def test_a_picture_becomes_a_file() -> None:
    picture = np.random.default_rng(1).integers(0, 256, (7, 11, 3), np.uint8)
    read = cv2.imdecode(np.frombuffer(pictures.png(picture), np.uint8), cv2.IMREAD_COLOR_RGB)
    np.testing.assert_array_equal(read, picture)


def test_pictures_become_a_clip() -> None:
    first = np.random.default_rng(1).integers(0, 256, (20, 30, 3), np.uint8)
    second = first.copy()
    second[4:9, 11:13] = 7
    frames = [first, second, second, first]
    file = np.frombuffer(pictures.clip(frames, 10), np.uint8)
    _, read = cv2.imdecodeanimation(file)
    assert list(read.durations) == [100, 100, 100, 2000]
    for frame, expected in zip(read.frames, frames, strict=True):
        np.testing.assert_array_equal(frame[..., 2::-1], expected)
    still = cv2.imdecode(file, cv2.IMREAD_COLOR_RGB)
    np.testing.assert_array_equal(still, first)
