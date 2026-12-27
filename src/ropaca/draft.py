"""Makes a profile and a model for an arm that ROS knows, from its URDF.

A URDF says how an arm is built and how far its joints turn. It doesn't say where the fingertips
are, what the arm can carry or how hard it may accelerate. Where the geometry gives something away,
this makes suggestions, and someone has to confirm or correct each of them.
"""

import itertools
import math
import xml.etree.ElementTree as ElementTree
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any
from urllib.parse import unquote, urlparse

import mujoco
import numpy as np
import yaml

from ropaca import APP_NAME, frames, urdf
from ropaca.robot import Robot
from ropaca.types import Array

MODEL, PROFILE, TIP = "arm.xml", "profile.yaml", "fingertips"
AXES: Mapping[str, tuple[int, int, int]] = {
    "+x": (1, 0, 0),
    "-x": (-1, 0, 0),
    "+y": (0, 1, 0),
    "-y": (0, -1, 0),
    "+z": (0, 0, 1),
    "-z": (0, 0, -1),
}
READABLE = (".stl", ".obj", ".msh")
HINGE = mujoco.mjtJoint.mjJNT_HINGE

# Degrees that ropaca stays away from the ends of a joint. The arm's own controller may stop there.
SPARE = 0.5
TOOL_SPEED = 0.25  # metres a second. Nobody has said how fast is safe for this arm


class CantUse(Exception):
    """This arm can't be used like that. The message says why, and what helps."""


@dataclass(frozen=True)
class Tip:
    """The point between the closed fingertips, and which way the hand points."""

    link: str
    out: str  # which axis of the link points out of the gripper
    along: str  # along which axis the fingers close
    mm: tuple[float, float, float]  # from the link's origin

    @property
    def rotation(self) -> Array:
        z, y = np.array(AXES[self.out], float), np.array(AXES[self.along], float)
        return np.column_stack([np.cross(y, z), y, z])


@dataclass(frozen=True)
class Fingers:
    """Positions of the gripper's joint, in millimetres, or in degrees if it turns."""

    closed: float
    opened: float
    opening_mm: float  # between the fingers when they are open


@dataclass(frozen=True)
class Known:
    """What its owner said, or agreed to."""

    name: str
    display_name: str
    arm_controller: str
    gripper_controller: str
    tip: Tip
    fingers: Fingers
    above_mm: float  # how far the arm's own origin is above the table
    payload_g: float
    speed_dps: float
    accel_dps2: float
    version: int = 1  # more if there was another arm of this name before


class Draft:
    """The arm as its URDF describes it, with only the joints that ropaca is going to move."""

    def __init__(
        self,
        urdf: str,
        joints: Sequence[str],
        gripper: str,
        home: Mapping[str, float],
        read: Callable[[str], bytes],
    ) -> None:
        """`home` says where the joints are in the home pose, and `read` gets a file that the URDF
        names. Raises CantUse, and what `read` raises."""
        self.joints, self.gripper, self.home = list(joints), gripper, home
        try:
            self._urdf = ElementTree.fromstring(urdf)  # noqa: S314 - from the user's own ROS
        except ElementTree.ParseError as error:
            raise CantUse(f"The arm's URDF can't be read: {error}.") from None
        self.files: dict[str, bytes] = {}
        self._keep_only_what_matters()
        self._fetch(read)
        options = ElementTree.SubElement(ElementTree.SubElement(self._urdf, "mujoco"), "compiler")
        # Fixed links stay, because one of them may be the tool. Some links have no mass at all.
        options.attrib.update(fusestatic="false", boundmass="0.001", boundinertia="0.000001")
        options.attrib.update(balanceinertia="true", strippath="false")
        text = ElementTree.tostring(self._urdf, encoding="unicode")
        try:
            self._spec = mujoco.MjSpec.from_string(text, assets=self.files)
            self.model: mujoco.MjModel = self._spec.compile()
            # ROS may name them in any order, and here it is from the base to the gripper.
            self.joints.sort(key=lambda name: int(self.model.joint(name).bodyid[0]))
        except ValueError as error:
            raise CantUse(
                f"MuJoCo can't build this arm from its URDF. {' '.join(str(error).split())}"
            ) from None
        for name in self.joints:
            low, high = self._ends(name)
            if not low <= round(math.degrees(home[name]), 2) <= high:
                raise CantUse(
                    f"In this home pose, {name} is right at its end. {APP_NAME} only uses it from "
                    f"{low:g} to {high:g} degrees. Turn it back a little, and begin again."
                )

    # --- Reading ------------------------------------------------------------------------------

    def _keep_only_what_matters(self) -> None:
        """Joints that ropaca doesn't move stay where they are."""
        used = {*self.joints, self.gripper}
        named = {joint.get("name", ""): joint for joint in self._urdf.findall("joint")}
        if missing := sorted(used - named.keys()):
            raise CantUse(f"The arm's URDF has no joint called {missing[0]}.")
        self.speeds: dict[str, float] = {}
        self.fixed: list[str] = []
        for name, joint in named.items():
            mimic, limit = joint.find("mimic"), joint.find("limit")
            if name in used:
                if joint.get("type") not in ("revolute", "continuous", "prismatic"):
                    raise CantUse(f"The joint {name} neither turns nor slides.")
                self.speeds[name] = float((limit.get("velocity") if limit is not None else 0) or 0)
            elif mimic is None or mimic.get("joint") not in used:
                if joint.get("type") != "fixed":
                    self.fixed.append(name)
                joint.set("type", "fixed")
                for each in (mimic, limit):
                    if each is not None:
                        joint.remove(each)
        for tag in ("ros2_control", "gazebo", "transmission", "mujoco"):
            for element in self._urdf.findall(tag):
                self._urdf.remove(element)

    def _fetch(self, read: Callable[[str], bytes]) -> None:
        """Only the shapes that count for collisions, or what a link looks like if it has none."""
        renamed: dict[str, str] = {}
        for link in self._urdf.findall("link"):
            shapes, looks = link.findall("collision"), link.findall("visual")
            for element in looks:
                link.remove(element)
            if not shapes:
                shapes = [each for each in looks if _is_readable(each)]
                for element in shapes:
                    element.tag = "collision"
                    link.append(element)
            for mesh in (each for shape in shapes for each in shape.iter("mesh")):
                file = mesh.get("filename", "")
                if not _is_readable(mesh):
                    raise CantUse(
                        f"The shape of {link.get('name')} is in {file}, and MuJoCo only reads STL "
                        "and OBJ files. Convert it, for example with MeshLab, and change the "
                        "arm's URDF."
                    )
                if file not in renamed:
                    here = PurePosixPath(unquote(urlparse(file).path))
                    renamed[file] = f"{len(renamed)}-{here.stem}{here.suffix.lower()}"
                    self.files[renamed[file]] = _binary_stl(read(file))
                mesh.set("filename", renamed[file])

    # --- What the geometry gives away -----------------------------------------------------------

    @property
    def hand(self) -> str:
        """The link that the fingers are on."""
        finger = self.model.joint(self.gripper).bodyid[0]
        return str(self.model.body(self.model.body_parentid[finger]).name)

    @property
    def links(self) -> list[str]:
        """All that move with the last joint."""
        last, model = int(self.model.joint(self.joints[-1]).bodyid[0]), self.model
        moving = {last}
        for body in range(last + 1, model.nbody):
            if int(model.body_parentid[body]) in moving:
                moving.add(body)
        return [str(model.body(body).name) for body in sorted(moving)]

    def suggest_fingers(self) -> Fingers:
        """Closed is where the fingertips are closer together."""
        ends = sorted(self.finger_range)
        (closed, narrow), (opened, wide) = sorted(
            ((end, self._gap(end)[0]) for end in ends), key=lambda each: each[1]
        )
        if not self.turns:  # each finger moves as far as its joint
            joint = self.model.joint(self.gripper).id
            followers = [i for i in range(self.model.neq) if self.model.eq_obj2id[i] == joint]
            both = 1 + sum(abs(float(self.model.eq_data[i][1])) for i in followers)
            narrow, wide = 0, both * abs(opened - closed)
        scale = _scale(self.turns)
        return Fingers(
            round(closed * scale, 1), round(opened * scale, 1), round(1000 * (wide - narrow))
        )

    def suggest_tip(self, link: str, fingers: Fingers) -> Tip:
        closed = fingers.closed / _scale(self.turns)
        place, turned = self._pose(link, closed)
        _, meet, tips = self._gap(closed)
        joint, data = self.model.joint(self.gripper), self._data(closed)
        finger = int(joint.bodyid[0])
        axis = turned.T @ data.xmat[finger].reshape(3, 3) @ joint.axis
        base = data.xpos[finger] if self.turns else data.xpos[self.model.body_parentid[finger]]
        way = turned.T @ (meet - base)
        if self.turns:
            across = _nearest(axis)
            out = _nearest(way * (1 - abs(np.array(AXES[across]))))
            along = _nearest(np.cross(AXES[across], AXES[out]).astype(float))
        else:
            along = _nearest(axis)
            out = _nearest(way * (1 - abs(np.array(AXES[along]))))
        z = np.array(AXES[out], float)
        corners = (
            np.concatenate([self._corners(body, data) for body in self._fingers()]) - place
        ) @ turned
        # Between the fingers where they meet, at their very end, and in the middle of their width.
        y, width = abs(np.array(AXES[along], float)), (tips - place) @ turned
        x = 1 - abs(z) - y
        tip = y * (turned.T @ (meet - place)) + z * np.max(corners @ z)
        tip += x * (width.min(axis=0) + width.max(axis=0)) / 2
        return Tip(link, out, along.replace("-", "+"), _rounded(1000 * tip))

    @property
    def finger_range(self) -> tuple[float, float]:
        """How far the gripper's joint goes, in metres or radians."""
        low, high = self.model.joint(self.gripper).range
        return float(low), float(high)

    @property
    def turns(self) -> bool:
        """Whether the fingers turn, or slide."""
        return bool(self.model.joint(self.gripper).type[0] == HINGE)

    def _gap(self, gripper: float) -> tuple[float, Array, Array]:
        """How far the tip of the first finger is from the rest of the hand, where they are closest,
        and corners of that tip. The rest is the other finger, or what takes its place."""
        model, data = self.model, self._data(gripper)
        finger = int(model.joint(self.gripper).bodyid[0])
        base = data.xpos[finger] if self.turns else data.xpos[model.body_parentid[finger]]
        first = [body for body in self._fingers() if self._hangs_from(body, finger)]
        others = [body for body in self._hand_and_fingers() if body not in first]
        mine = np.concatenate([self._corners(body, data) for body in first])
        theirs = np.concatenate([self._corners(body, data) for body in others])
        if not len(mine) or not len(theirs):
            raise CantUse(f"The URDF doesn't say what shape the fingers at {self.gripper} have.")
        away = np.linalg.norm(mine - base, axis=1)
        tip = _some(mine[away >= 0.85 * away.max()])
        between = np.linalg.norm(tip[:, None] - _some(theirs)[None], axis=2)
        a, b = np.unravel_index(int(np.argmin(between)), between.shape)
        return float(between[a, b]), (tip[a] + _some(theirs)[b]) / 2, tip

    def _corners(self, body: int, data: mujoco.MjData) -> Array:
        """Those of all shapes of this body, or of the boxes around them."""
        model, found = self.model, [np.empty((0, 3))]
        for geom in range(model.ngeom):
            if int(model.geom_bodyid[geom]) != body:
                continue
            mesh = int(model.geom_dataid[geom])
            if mesh >= 0:
                start = model.mesh_vertadr[mesh]
                corners = model.mesh_vert[start : start + model.mesh_vertnum[mesh]]
            else:
                signs = np.array(list(itertools.product((-1, 1), repeat=3)))
                corners = model.geom_aabb[geom][:3] + signs * model.geom_aabb[geom][3:]
            turned = data.geom_xmat[geom].reshape(3, 3)
            found.append(data.geom_xpos[geom] + corners @ turned.T)
        return np.concatenate(found)

    def _hangs_from(self, body: int, ancestor: int) -> bool:
        while body and body != ancestor:
            body = int(self.model.body_parentid[body])
        return body == ancestor

    def _hand_and_fingers(self) -> list[int]:
        return [self.model.body(name).id for name in self.links]

    def _fingers(self) -> list[int]:
        """The bodies that the gripper's joint moves, and those of joints that follow it."""
        model = self.model
        leader = model.joint(self.gripper).id
        joints = {leader} | {
            int(model.eq_obj1id[i]) for i in range(model.neq) if model.eq_obj2id[i] == leader
        }
        moving = {int(model.jnt_bodyid[joint]) for joint in joints}
        for body in range(1, model.nbody):
            if int(model.body_parentid[body]) in moving:
                moving.add(body)
        return sorted(moving)

    def _data(self, gripper: float) -> mujoco.MjData:
        model, data = self.model, mujoco.MjData(self.model)
        for name in self.joints:
            data.qpos[model.joint(name).qposadr[0]] = self.home[name]
        finger = model.joint(self.gripper)
        data.qpos[finger.qposadr[0]] = gripper
        for i in range(model.neq):
            if model.eq_obj2id[i] == finger.id:
                offset, slope = model.eq_data[i][:2]
                data.qpos[model.jnt_qposadr[model.eq_obj1id[i]]] = offset + slope * gripper
        mujoco.mj_kinematics(model, data)
        return data

    def _pose(self, link: str, gripper: float) -> tuple[Array, Array]:
        body, data = self.model.body(link).id, self._data(gripper)
        return data.xpos[body].copy(), data.xmat[body].reshape(3, 3).copy()

    # --- Writing ------------------------------------------------------------------------------

    def write(self, folder: Path, known: Known) -> Robot:
        """Raises FileError if the arm and its profile don't fit together after all."""
        spec = self._spec.copy()
        spec.body(known.tip.link).add_site(
            name=TIP,
            pos=np.array(known.tip.mm) / 1000,
            quat=frames.quaternion(known.tip.rotation),
        )
        spec.compile()
        folder.mkdir(parents=True, exist_ok=True)
        for name, data in self.files.items():
            (folder / name).write_bytes(data)
        (folder / MODEL).write_text(spec.to_xml(), encoding="utf-8")
        text = yaml.safe_dump(self._profile(known), sort_keys=False, allow_unicode=True)
        (folder / PROFILE).write_text(text, encoding="utf-8")
        return Robot.load(folder / PROFILE)

    def _profile(self, known: Known) -> dict[str, Any]:
        unit, fingers = "deg" if self.turns else "mm", known.fingers
        far = math.ceil(1000 * self._reach())
        return {
            "schema_version": 1,
            "model": known.name,
            "profile_version": f"{known.version}.0.0",
            "display_name": known.display_name,
            "author": "its owner",
            "license": "unknown",
            "controller": {
                "backend": "ros2",
                "arm_controller": known.arm_controller,
                "gripper_controller": known.gripper_controller,
            },
            "geometry": {
                "file": MODEL,
                "tool_link": TIP,
                "base_offset": self._base(known),
            },
            "joints": [self._joint(name, known) for name in self.joints],
            "gripper": {
                "type": "pivot" if self.turns and not self.model.neq else "parallel",
                "joint": self.gripper,
                f"closed_{unit}": fingers.closed,
                f"open_{unit}": fingers.opened,
                "max_opening_mm": fingers.opening_mm,
                "feedback": "position",
            },
            "cameras": [{"role": "front", "mount": "fixed"}],
            "limits": {
                "payload_g": known.payload_g,
                "payload_source": "manufacturer",
                "max_tool_speed_mps": TOOL_SPEED,
                "workspace_mm": {"min": [-far, -far, 0], "max": [far, far, 2 * far]},
            },
            "stop_mode": "hold",
        }

    def _joint(self, name: str, known: Known) -> dict[str, Any]:
        low, high = self._ends(name)
        top = math.degrees(self.speeds[name]) or math.inf
        return {
            "name": name,
            "limits_deg": [low, high],
            "home_deg": round(math.degrees(self.home[name]), 2),
            "max_speed_dps": round(min(known.speed_dps, top, 720), 1),
            "max_accel_dps2": known.accel_dps2,
            "feedback": "position",
        }

    def _ends(self, name: str) -> tuple[float, float]:
        """If it can turn more than once, at most half a turn from home: nobody knows about the
        cables."""
        home, joint = math.degrees(self.home[name]), self.model.joint(name)
        low, high = np.degrees(joint.range) if joint.limited[0] else (-math.inf, math.inf)
        low, high = low + SPARE, high - SPARE
        if high - low > 360:
            low, high = max(low, home - 180), min(high, home + 180)
        return math.ceil(10 * low) / 10, math.floor(10 * high) / 10

    def _base(self, known: Known) -> dict[str, list[float]]:
        """ropaca's origin is on the table under the first axis, and the hand is in front of it."""
        closed = known.fingers.closed / _scale(self.turns)
        data, first = self._data(closed), self.model.joint(self.joints[0])
        axis = data.xmat[first.bodyid[0]].reshape(3, 3) @ first.axis
        origin = data.xpos[first.bodyid[0]] * [1, 1, 0] if abs(axis[2]) > 0.99 else np.zeros(3)
        x, y, _ = self._gap(closed)[1] - origin
        turn = -90 * round(math.degrees(math.atan2(y, x)) / 90)
        moved = -(frames.matrix(frames.from_rpy(0, 0, math.radians(turn))) @ origin)
        place = _rounded(1000 * moved)
        return {"xyz_mm": [place[0], place[1], known.above_mm], "rpy_deg": [0, 0, turn]}

    def _reach(self) -> float:
        """No further than all links in one line."""
        model = self.model
        body, far = int(model.joint(self.gripper).bodyid[0]), 0.0
        while body:
            far += float(np.linalg.norm(model.body_pos[body]))
            body = int(model.body_parentid[body])
        return far + 0.1


def _scale(turns: bool) -> float:
    return math.degrees(1) if turns else 1000


def _some(corners: Array, most: int = 1500) -> Array:
    """Enough of them for a suggestion. Some meshes have a hundred thousand."""
    return corners[:: math.ceil(len(corners) / most)]


def _rounded(place: Array) -> tuple[float, float, float]:
    x, y, z = (round(float(each), 1) + 0.0 for each in place)  # and no -0.0
    return x, y, z


def _nearest(way: Array) -> str:
    return max(AXES, key=lambda name: float(np.dot(AXES[name], way)))


def _is_readable(element: ElementTree.Element) -> bool:
    return all(
        PurePosixPath(urlparse(mesh.get("filename", "")).path).suffix.lower() in READABLE
        for mesh in element.iter("mesh")
    )


def _binary_stl(data: bytes) -> bytes:
    """MuJoCo doesn't read STL files that are written as text."""
    if not data[:200].lstrip().startswith(b"solid") or b"facet" not in data[:1000]:
        return data
    numbers = [
        [float(each) for each in line.split()[1:4]]
        for line in data.decode("ascii", "replace").splitlines()
        if line.split()[:1] == ["vertex"]
    ]
    corners = np.array(numbers).reshape(-1, 3, 3)
    return urdf.binary_stl(corners)
