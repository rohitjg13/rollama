"""Writes the URDF of an arm, which is how ROS describes them.

Its first link is ropaca's base frame, on the table, and it has a link for ropaca's tool frame. Both
have names that no arm uses for something else.
"""

import struct
import xml.etree.ElementTree as ElementTree
from pathlib import Path

import mujoco
import numpy as np

from ropaca import APP_NAME, frames
from ropaca.robot import HINGE, PREFIX, TOOL, Robot
from ropaca.types import Array

MODEL = "arm.urdf"
BASE, TIP = f"{APP_NAME}_base", f"{APP_NAME}_tool"

GEOM = mujoco.mjtGeom


def write(robot: Robot, folder: Path, speed: float = 1) -> str:
    """Put the URDF and its meshes in this folder, and return the URDF. The meshes have their whole
    path in it, because programs in ROS start in folders of their own. `speed` is a share of what
    the arm may do.

    Raises ValueError if a URDF can't describe this arm.
    """
    folder = folder.resolve()
    folder.mkdir(parents=True, exist_ok=True)
    model = robot.model
    root = ElementTree.Element("robot", name=robot.profile.model)
    for body in range(model.nbody):  # the first one is whatever never moves, such as a foot
        _add_link(root, model, body, folder)
        if body:
            _add_joint(root, robot, body, speed)
    tool = model.site(TOOL)
    ElementTree.SubElement(root, "link", name=TIP)
    joint = ElementTree.SubElement(root, "joint", name=TIP, type="fixed")
    ElementTree.SubElement(joint, "parent", link=_name(model, int(tool.bodyid[0])))
    ElementTree.SubElement(joint, "child", link=TIP)
    _add_origin(joint, tool.pos, tool.quat)
    ElementTree.indent(root)
    text = ElementTree.tostring(root, encoding="unicode")
    (folder / MODEL).write_text(text, encoding="utf-8")
    return text


def binary_stl(triangles: Array) -> bytes:
    """Three corners for each triangle. Whoever reads this works out the normals."""
    kinds = [("normal", "<f4", 3), ("corners", "<f4", (3, 3)), ("nothing", "<u2")]
    records = np.zeros(len(triangles), dtype=kinds)
    records["corners"] = triangles
    return bytes(80) + struct.pack("<I", len(records)) + records.tobytes()


def _name(model: mujoco.MjModel, body: int) -> str:
    return str(model.body(body).name).removeprefix(PREFIX) if body else BASE


def _add_link(root: ElementTree.Element, model: mujoco.MjModel, body: int, folder: Path) -> None:
    link = ElementTree.SubElement(root, "link", name=_name(model, body))
    if model.body_mass[body] > 0:
        inertial = ElementTree.SubElement(link, "inertial")
        _add_origin(inertial, model.body_ipos[body], model.body_iquat[body])
        ElementTree.SubElement(inertial, "mass", value=_numbers(model.body_mass[body]))
        x, y, z = (_numbers(each) for each in model.body_inertia[body])
        ElementTree.SubElement(inertial, "inertia", ixx=x, iyy=y, izz=z, ixy="0", ixz="0", iyz="0")
    geoms = np.flatnonzero(model.geom_bodyid == body)
    solid = (model.geom_contype[geoms] | model.geom_conaffinity[geoms]) != 0
    # Some models only have one kind. Then those shapes are for both.
    for tag, chosen in (("visual", geoms[~solid]), ("collision", geoms[solid])):
        for geom in chosen if len(chosen) else geoms:
            _add_shape(link, tag, model, int(geom), folder)


def _add_shape(
    link: ElementTree.Element, tag: str, model: mujoco.MjModel, geom: int, folder: Path
) -> None:
    kind, (a, b, c) = GEOM(int(model.geom_type[geom])), model.geom_size[geom]
    place, turned = model.geom_pos[geom], model.geom_quat[geom]
    up = frames.matrix(tuple(turned))[:, 2]
    shapes: list[tuple[str, dict[str, str], Array]]
    if kind == GEOM.mjGEOM_MESH:
        shapes = [("mesh", {"filename": _write_mesh(model, geom, folder).as_uri()}, place)]
    elif kind == GEOM.mjGEOM_BOX:
        shapes = [("box", {"size": _numbers(2 * a, 2 * b, 2 * c)}, place)]
    elif kind == GEOM.mjGEOM_SPHERE:
        shapes = [("sphere", {"radius": _numbers(a)}, place)]
    elif kind in (GEOM.mjGEOM_CYLINDER, GEOM.mjGEOM_CAPSULE):
        size = {"radius": _numbers(a), "length": _numbers(2 * b)}
        shapes = [("cylinder", size, place)]
        if kind == GEOM.mjGEOM_CAPSULE:  # URDF has none
            ends = (place - b * up, place + b * up)
            shapes += [("sphere", {"radius": _numbers(a)}, end) for end in ends]
    else:
        raise ValueError(
            f"A URDF has no shape like one of {_name(model, int(model.geom_bodyid[geom]))}: "
            f"{kind.name.removeprefix('mjGEOM_').lower()}."
        )
    for name, size, middle in shapes:
        element = ElementTree.SubElement(link, tag)
        _add_origin(element, middle, turned)
        ElementTree.SubElement(ElementTree.SubElement(element, "geometry"), name, size)


def _write_mesh(model: mujoco.MjModel, geom: int, folder: Path) -> Path:
    mesh = int(model.geom_dataid[geom])
    file = folder / f"mesh-{mesh}.stl"
    start, first = model.mesh_vertadr[mesh], model.mesh_faceadr[mesh]
    corners = model.mesh_vert[start : start + model.mesh_vertnum[mesh]]
    faces = model.mesh_face[first : first + model.mesh_facenum[mesh]]
    file.write_bytes(binary_stl(corners[faces]))
    return file


def _add_joint(root: ElementTree.Element, robot: Robot, body: int, share: float) -> None:
    model, name = robot.model, _name(robot.model, body)
    count, first = int(model.body_jntnum[body]), int(model.body_jntadr[body])
    if count > 1:
        raise ValueError(f"{name} has {count} joints, and in a URDF each link has one at most.")
    if not count:
        joint = ElementTree.SubElement(root, "joint", name=f"{name}_stays", type="fixed")
    else:
        if model.jnt_pos[first].any() or model.qpos0[model.jnt_qposadr[first]]:
            # ponytail: no arm so far has one of these. Moving the link's frame would solve it.
            raise ValueError(f"The joint of {name} isn't at 0 or not at the link's origin.")
        turns = model.jnt_type[first] == HINGE
        joint = ElementTree.SubElement(
            root,
            "joint",
            name=str(model.joint(first).name).removeprefix(PREFIX),
            type="revolute" if turns else "prismatic",
        )
    ElementTree.SubElement(joint, "parent", link=_name(model, int(model.body_parentid[body])))
    ElementTree.SubElement(joint, "child", link=name)
    _add_origin(joint, model.body_pos[body], model.body_quat[body])
    if count:
        ElementTree.SubElement(joint, "axis", xyz=_numbers(*model.jnt_axis[first]))
        _add_limits(joint, robot, first, share)


def _add_limits(element: ElementTree.Element, robot: Robot, joint: int, share: float) -> None:
    """Those of ropaca's profile, which may be narrower than the model's."""
    model, name = robot.model, str(robot.model.joint(joint).name)
    curve = robot.follows(name)
    (low, high), speed = model.jnt_range[joint], np.pi
    fingers = [robot.finger(opening) for opening in (0, 1)]
    if name in robot.joints:
        i = robot.joints.index(name)
        (low, high), speed = robot.limits[i], robot.max_speed[i]
    elif name == robot.gripper:
        low, high = sorted(fingers)
        speed = (high - low) / robot.profile.gripper.seconds_to_close
    elif curve is not None:
        *bends, slope, offset = curve
        if any(bends):
            raise ValueError(f"{name.removeprefix(PREFIX)} follows another joint on a curve.")
        low, high = sorted(slope * finger + offset for finger in fingers)
        speed = (high - low) / robot.profile.gripper.seconds_to_close
        ElementTree.SubElement(
            element,
            "mimic",
            joint=robot.gripper.removeprefix(PREFIX),
            multiplier=_numbers(slope),
            offset=_numbers(offset),
        )
    # A URDF has to name a force, and a profile doesn't know it.
    ElementTree.SubElement(
        element,
        "limit",
        lower=_numbers(low),
        upper=_numbers(high),
        velocity=_numbers(share * speed),
        effort=_numbers(model.jnt_actfrcrange[joint][1]),
    )


def _add_origin(element: ElementTree.Element, place: Array, turned: Array) -> None:
    rotation = frames.rpy(frames.matrix(tuple(turned)))
    ElementTree.SubElement(element, "origin", xyz=_numbers(*place), rpy=_numbers(*rotation))


def _numbers(*values: float) -> str:
    """In full. If a limit were rounded, an arm that is right there would be outside, and MoveIt
    would refuse to move it."""
    return " ".join(repr(float(each)) for each in values)
