"""An arm's URDF becomes a profile. The arm is the same as in tests/arms/sketch, so both have to
come out alike."""

import runpy
from collections.abc import Callable
from pathlib import Path

import numpy as np
import pytest

from ropaca.draft import CantUse, Draft, Fingers, Known, Tip
from ropaca.kinematics import Kinematics
from ropaca.robot import Robot

TRIED = runpy.run_path(str(Path(__file__).parents[1] / "ros/try/arm.py"))
PLAIN: str = TRIED["urdf"]("mock_components/GenericSystem").replace(" />", "/>")
JOINTS = ["roll", "wrist", "waist", "elbow", "shoulder"]  # ROS has an order of its own
HOME = {"waist": 0.0, "shoulder": 0.0, "elbow": 0.0, "wrist": np.pi / 2, "roll": 0.0}


def nothing(file: str) -> bytes:
    raise AssertionError(f"nobody has to read {file}")


def drawn(urdf: str = PLAIN, read: Callable[[str], bytes] = nothing) -> Draft:
    return Draft(urdf, JOINTS, "left_finger", HOME, read)


def known(draft: Draft) -> Known:
    fingers = draft.suggest_fingers()
    tip = draft.suggest_tip(draft.hand, fingers)
    return Known("my-arm", "My arm", "arm", "hand", tip, fingers, -10, 100, 120, 480)


def test_it_comes_out_like_the_one_that_was_made_by_hand(tmp_path: Path, sketch: Robot) -> None:
    draft = drawn()
    assert draft.fixed == []
    assert draft.suggest_fingers() == Fingers(0, 32, 64)
    assert draft.suggest_tip(draft.hand, draft.suggest_fingers()) == Tip(
        "roll_link", "+y", "+x", (0, 70, 0)
    )
    robot = draft.write(tmp_path / "my-arm", known(draft))
    assert [joint.name for joint in robot.profile.joints] == [
        "waist",
        "shoulder",
        "elbow",
        "wrist",
        "roll",
    ]
    ours, theirs = Kinematics(robot), Kinematics(sketch)
    for joints in np.random.default_rng(1).uniform(-1.5, 1.5, (20, 5)):
        a, b = ours.tool(joints), theirs.tool(joints)
        assert a.position == pytest.approx(b.position, abs=1e-4)
        assert a.rotation == pytest.approx(b.rotation, abs=1e-4)
    for joint, by_hand in zip(robot.profile.joints, sketch.profile.joints, strict=True):
        assert joint.limits_deg == pytest.approx(by_hand.limits_deg, abs=0.6)
        assert joint.home_deg == pytest.approx(by_hand.home_deg, abs=0.01)
    # The second finger follows the first.
    opened = robot.qpos(robot.home, 1)
    assert sorted(opened)[-3:] == pytest.approx([0.032, 0.032, np.pi / 2])


def test_an_arm_that_stands_at_the_end_of_a_joint() -> None:
    """ropaca keeps away from there, so it couldn't begin at home."""
    with pytest.raises(
        CantUse, match=r"wrist is right at its end\..* from -99\.4 to 119\.4 degrees"
    ):
        Draft(PLAIN, JOINTS, "left_finger", HOME | {"wrist": np.radians(120)}, nothing)


def test_what_ropaca_does_not_move_stays_where_it_is(tmp_path: Path) -> None:
    more = (
        '<link name="wheel"/><joint name="wheel" type="continuous"><parent link="foot"/>'
        '<child link="wheel"/><axis xyz="0 1 0"/></joint><gazebo/></robot>'
    )
    draft = drawn(
        PLAIN.replace("</robot>", more).replace(
            'name="roll" type="revolute"', 'name="roll" type="continuous"'
        )
    )
    assert draft.fixed == ["wheel"]
    robot = draft.write(tmp_path / "my-arm", known(draft))
    assert robot.profile.joints[-1].limits_deg == (-180, 180)  # nobody knows about the cables


TRIANGLES = [
    ((0, 0, 0), (0.05, 0, 0), (0, 0.05, 0)),
    ((0, 0, 0), (0, 0.05, 0), (0, 0, 0.05)),
    ((0, 0, 0), (0, 0, 0.05), (0.05, 0, 0)),
    ((0.05, 0, 0), (0, 0, 0.05), (0, 0.05, 0)),
]
AS_TEXT = "solid it\n" + "".join(
    "facet normal 0 0 0\nouter loop\n"
    + "".join(f"vertex {x} {y} {z}\n" for x, y, z in corners)
    + "endloop\nendfacet\n"
    for corners in TRIANGLES
)


def with_mesh(file: str, tag: str = "collision") -> str:
    shape = '<cylinder radius="0.03" length="0.045"/></geometry></collision>'
    assert shape in PLAIN
    start, end = PLAIN.split(shape)
    head, _, rest = start.rpartition("<collision>")
    return f'{head}<{tag}>{rest}<mesh filename="{file}"/></geometry></{tag}>{end}'


@pytest.mark.parametrize("tag", ["collision", "visual"])
def test_a_mesh_comes_along(tmp_path: Path, tag: str) -> None:
    """Also one that is written as text, and one that is only there to look at if there is no
    other."""
    asked = []

    def read(file: str) -> bytes:
        asked.append(file)
        return AS_TEXT.encode()

    draft = drawn(with_mesh("package://an_arm/meshes/turret%201.STL", tag), read)
    assert asked == ["package://an_arm/meshes/turret%201.STL"]
    robot = draft.write(tmp_path / "my-arm", known(draft))
    assert sorted(file.name for file in robot.files) == ["0-turret 1.stl", "arm.xml"]
    assert robot.model.nmesh == 1
    assert Robot.load(tmp_path / "my-arm/profile.yaml").model.nmesh == 1


@pytest.mark.parametrize(
    ("urdf", "why"),
    [
        (
            with_mesh("package://an_arm/turret.dae"),
            r"waist_link is in .*turret\.dae, and MuJoCo only",
        ),
        (PLAIN.replace('"elbow"', '"knee"'), "no joint called elbow"),
        (PLAIN[:-9], "can't be read"),
        (
            PLAIN.replace('<child link="foot"/>', '<child link="feet"/>'),
            "MuJoCo can't build this arm",
        ),
    ],
    ids=["a kind of mesh", "another arm", "cut off", "a mistake"],
)
def test_what_cannot_be_used(urdf: str, why: str) -> None:
    with pytest.raises(CantUse, match=why):
        drawn(urdf)
