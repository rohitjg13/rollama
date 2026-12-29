"""An arm's URDF, read again by MuJoCo, is the same arm."""

from pathlib import Path

import mujoco
import numpy as np
import pytest

from ropaca import frames, library, urdf
from ropaca.robot import PREFIX, TOOL, Robot
from ropaca.template import Measured, Sizes, draw

ARMS = ["so101", "wx250s", "panda", "gen3lite", "rx200", "koch", "xarm7", "vx300s", "arx-l5"]


@pytest.fixture
def drawn(tmp_path: Path) -> Robot:
    """One that was measured at home. Its foot belongs to no joint."""
    ends = dict.fromkeys(("base", "shoulder", "elbow", "wrist", "hand"), (-80.0, 80.0))
    servos = [{"type": "pwm_servo", "channel": channel} for channel in range(6)]
    sizes = Sizes(shoulder=95, upper=140, lower=130, hand=130, thick=44, opening=50)
    return draw(tmp_path / "drawn", Measured("drawn", "Drawn", sizes, servos, ends, (0, 90)))


@pytest.mark.parametrize("name", ["sketch", "drawn", *ARMS])
def test_it_is_the_same_arm(name: str, tmp_path: Path, sketch: Robot, drawn: Robot) -> None:
    robot = {"sketch": sketch, "drawn": drawn}.get(name) or library.arm(name)
    text = urdf.write(robot, tmp_path)
    assert (tmp_path / urdf.MODEL).read_text() == text
    keep = '<mujoco><compiler fusestatic="false" discardvisual="false" strippath="false"/></mujoco>'
    text = text.replace(tmp_path.as_uri(), tmp_path.as_posix())  # MuJoCo wants no address
    text = text.replace("</robot>", f"{keep}</robot>")
    model = mujoco.MjModel.from_xml_string(text)
    for body in range(robot.model.nbody):  # what never moves has a shape too
        link = robot.model.body(body).name.removeprefix(PREFIX) if body else urdf.BASE
        assert (model.body(link).geomnum > 0) == (robot.model.body_geomnum[body] > 0), link
    ours, theirs = mujoco.MjData(robot.model), mujoco.MjData(model)
    chance = np.random.default_rng(2)
    for _ in range(5):
        joints = chance.uniform(robot.limits[:, 0], robot.limits[:, 1])
        ours.qpos[:] = robot.qpos(joints, float(chance.uniform()))
        for i in range(model.njnt):  # the followers too, which a URDF ties to the gripper
            there = robot.model.joint(PREFIX + model.joint(i).name).qposadr[0]
            theirs.qpos[model.jnt_qposadr[i]] = ours.qpos[there]
        mujoco.mj_kinematics(robot.model, ours)
        mujoco.mj_kinematics(model, theirs)
        for body in range(1, robot.model.nbody):
            same = theirs.body(robot.model.body(body).name.removeprefix(PREFIX))
            assert same.xpos == pytest.approx(ours.xpos[body], abs=1e-5)
            assert same.xmat == pytest.approx(ours.xmat[body], abs=1e-5)
        assert theirs.body(urdf.TIP).xpos == pytest.approx(ours.site(TOOL).xpos, abs=1e-5)
        assert theirs.body(urdf.TIP).xmat == pytest.approx(ours.site(TOOL).xmat, abs=1e-5)
        _the_same_fingers(robot, model, ours)
    moving = mujoco.mj_getTotalmass(model) - model.body(urdf.BASE).mass[0]
    assert moving == pytest.approx(mujoco.mj_getTotalmass(robot.model), rel=1e-4)
    for joint, (low, high) in zip(robot.profile.joints, robot.limits, strict=True):
        assert (model.joint(joint.name).range == [low, high]).all()  # MoveIt is that strict


def _the_same_fingers(robot: Robot, model: mujoco.MjModel, ours: mujoco.MjData) -> None:
    for i in range(model.neq):
        follower, leader = (
            model.joint(int(joint)).name for joint in (model.eq_obj1id[i], model.eq_obj2id[i])
        )
        offset, slope = model.eq_data[i][:2]
        moved = ours.joint(PREFIX + leader).qpos[0]
        assert ours.joint(PREFIX + follower).qpos[0] == pytest.approx(offset + slope * moved)
    assert model.neq == robot.model.neq


@pytest.mark.parametrize("pitch", [0.3, np.pi / 2, -np.pi / 2])
def test_rpy_and_back(pitch: float) -> None:
    turned = frames.matrix(frames.from_rpy(0.4, pitch, -2.5))
    assert frames.matrix(frames.from_rpy(*frames.rpy(turned))) == pytest.approx(turned, abs=1e-9)
