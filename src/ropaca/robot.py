"""A robot profile joined to its geometry, in ropaca's own frames.

Model files put their origin, directions and tool point wherever their author liked. This is the
only place that knows about that. Everything after it uses the frames in docs/conventions.md.
"""

import copy
import functools
import logging
import math
from collections.abc import Iterable
from pathlib import Path

import mujoco
import numpy as np

from ropaca import frames
from ropaca.schemas import FileError, Profile, files, load_profile
from ropaca.schemas.profile import Offset
from ropaca.types import Array

# In a simulated scene, everything that belongs to the arm has a name that starts like this.
PREFIX = "arm/"
TOOL = PREFIX + "tool"

HINGE, SLIDE = mujoco.mjtJoint.mjJNT_HINGE, mujoco.mjtJoint.mjJNT_SLIDE

# Or else MuJoCo writes its warnings to a file in whatever folder the user happens to be in.
mujoco.set_mju_user_warning(logging.getLogger(__name__).warning)


class Robot:
    """One arm: what its profile says, and a MuJoCo model of the arm alone."""

    def __init__(self, profile: Profile, file: Path) -> None:
        """`file` is the profile's own file. Raises FileError if it doesn't match the geometry."""
        self.profile = profile
        self.file = file
        self._spec = self._read()
        self._check()

        scene = mujoco.MjSpec()
        self.add_to(scene)
        self.model: mujoco.MjModel = scene.compile()

        self.joints = tuple(PREFIX + joint.name for joint in profile.joints)
        self.limits: Array = np.array([joint.limits for joint in profile.joints])
        self.home: Array = np.array([joint.home for joint in profile.joints])
        self.max_speed: Array = np.array([joint.max_speed for joint in profile.joints])
        self.max_accel: Array = np.array([joint.max_accel for joint in profile.joints])

        self.gripper = PREFIX + profile.gripper.joint
        self._arm = [self.model.joint(name).qposadr[0] for name in self.joints]
        self._finger = self.model.joint(self.gripper).qposadr[0]
        self._linked = self._find_linked_joints()

    @classmethod
    def load(cls, file: Path) -> "Robot":
        return cls(load_profile(file), file)

    def add_to(self, scene: mujoco.MjSpec) -> None:
        """Put the arm in a scene whose world frame is the base frame."""
        base = self.profile.geometry.base_offset
        mount = scene.worldbody.add_frame(pos=base.xyz, quat=frames.from_rpy(*base.rpy))
        arm = self._spec.copy()
        arm.option = scene.option  # the scene decides, and MuJoCo complains if the two differ
        scene.attach(arm, prefix=PREFIX, frame=mount)

    def finger(self, opening: float) -> float:
        """The position of the gripper's joint when it is this far open, from 0 to 1."""
        closed, open_ = self._finger_range
        return closed + opening * (open_ - closed)

    def opening(self, finger: float) -> float:
        """The reverse of `finger`."""
        closed, open_ = self._finger_range
        return (finger - closed) / (open_ - closed)

    def qpos(self, joints: Array, gripper: float) -> Array:
        """The state of `model` with the arm like this, including fingers that follow another."""
        state: Array = self.model.qpos0.copy()
        state[self._arm] = joints
        state[self._finger] = self.finger(gripper)
        for follower, leader, curve in self._linked:
            moved = state[leader] - self.model.qpos0[leader]
            state[follower] = self.model.qpos0[follower] + np.polyval(curve, moved)
        return state

    def follows(self, joint: str) -> Array | None:
        """For a finger that the gripper's joint takes along: the polynomial for its position."""
        place = self.model.joint(joint).qposadr[0]
        for follower, leader, curve in self._linked:
            if follower == place and leader == self._finger:
                return curve
        return None

    @property
    def files(self) -> list[Path]:
        """All that the arm's model is made of."""
        spec, model = self._spec, self.file.parent / self.profile.geometry.file
        shapes = [each.file for each in (*spec.meshes, *spec.hfields, *spec.skins)]
        paint = [name for each in spec.textures for name in (each.file, *each.cubefiles)]
        named = [(spec.meshdir, name) for name in shapes] + [
            (spec.texturedir, name) for name in paint
        ]
        return [model, *(model.parent / folder / name for folder, name in named if name)]

    @functools.cached_property
    def fingertips(self) -> float:
        """How far the closed fingers stick out beyond the tool point, where the hand points."""
        near = np.linspace(-0.01, 0.01, 5)
        return self.sticks_out(0, (0, 0, 1), [(x, y, 0) for x in near for y in near])

    def sticks_out(
        self,
        gripper: float,
        way: tuple[float, float, float],
        seen: Iterable[Array | tuple[float, ...]],
    ) -> float:
        """How far the hand goes on from the tool point in this direction, which is minus that far
        if it ends before. All of it is in the tool's own frame.

        It looks back at the hand from outside, along lines through the points in `seen`. 0 if it
        sees nothing there.
        """
        model, data, tool = self._hand, mujoco.MjData(self._hand), TOOL
        data.qpos[:] = self.qpos(self.home, gripper)
        mujoco.mj_kinematics(model, data)
        middle, turned = data.site(tool).xpos, data.site(tool).xmat.reshape(3, 3)
        outside, back = 0.3, turned @ np.negative(way)
        only_the_hand, hit = np.array([1, 0, 0, 0, 0, 0], np.uint8), np.zeros(1, np.int32)
        distances = [
            mujoco.mj_ray(
                model,
                data,
                middle + turned @ point - outside * back,
                back,
                only_the_hand,
                1,
                -1,
                hit,
            )
            for point in np.array(list(seen), dtype=float)
        ]
        return outside - min((each for each in distances if each >= 0), default=outside)

    @functools.cached_property
    def _hand(self) -> mujoco.MjModel:
        """The model, with all that moves with the last joint in group 0, and nothing else in it."""
        model = copy.copy(self.model)
        last = model.joint(self.joints[-1]).bodyid[0]
        model.geom_group[:] = [
            0 if _hangs_from(model, int(body), last) else 1 for body in model.geom_bodyid
        ]
        return model

    @property
    def _finger_range(self) -> tuple[float, float]:
        gripper = self.profile.gripper
        if gripper.open_mm is not None:  # the profile makes sure that they come in pairs
            return (gripper.closed_mm or 0) / 1000, gripper.open_mm / 1000
        return math.radians(gripper.closed_deg or 0), math.radians(gripper.open_deg or 0)

    def _find_linked_joints(self) -> list[tuple[int, int, Array]]:
        """Joints that the model ties to another one, as (follower, leader, polynomial)."""
        found, model = [], self.model
        for i in range(model.neq):
            if model.eq_type[i] != mujoco.mjtEq.mjEQ_JOINT or model.eq_obj2id[i] < 0:
                continue
            follower = int(model.jnt_qposadr[model.eq_obj1id[i]])
            leader = int(model.jnt_qposadr[model.eq_obj2id[i]])
            offset, slope, *bends = model.eq_data[i][:5]
            if follower == self._finger and not any(bends) and slope:
                follower, leader, offset, slope = leader, follower, -offset / slope, 1 / slope
            found.append((follower, leader, np.array([*reversed(bends), slope, offset])))
        return found

    # --- Reading and checking the geometry ----------------------------------------------------

    def mistake(self, *field: str | int, problem: str, fix: str) -> FileError:
        """The error to raise about a field of the profile."""
        return files.mistake_at(self.file, field, problem, fix)

    def _read(self) -> mujoco.MjSpec:
        geometry = self.profile.geometry
        path = self.file.parent / geometry.file
        if not path.is_file():
            raise self.mistake(
                "geometry", "file", problem="There is no such file.", fix=f"It should be at {path}."
            )
        try:
            spec = mujoco.MjSpec.from_file(str(path))
        except ValueError as error:
            raise self.mistake(
                "geometry",
                "file",
                problem=f"MuJoCo can't read this file. {' '.join(str(error).split())}",
                fix="It should be a URDF or MJCF model, with its meshes in the same folder.",
            ) from None
        for key in list(spec.keys):
            spec.delete(key)  # saved poses, which wouldn't fit once the arm is in a scene
        link = geometry.tool_link
        place = spec.site(link) or spec.body(link)
        if place is None:
            raise self.mistake(
                "geometry",
                "tool_link",
                problem=f"The geometry has no link, body or site called `{link}`.",
                fix=f"It has: {', '.join(n for n in (b.name for b in spec.bodies) if n)}.",
            )
        _add_tool(place, geometry.tool_offset)
        return spec

    def _check(self) -> None:
        """Every joint of the profile is in the geometry, and the other way round."""
        profile, spec = self.profile, self._spec
        known = {joint.name: joint for joint in spec.joints}
        followers = {
            name
            for equality in spec.equalities
            if equality.type == mujoco.mjtEq.mjEQ_JOINT
            for name in (equality.name1, equality.name2)
        }
        try:
            model = spec.copy().compile()
        except ValueError as error:
            raise self.mistake(
                "geometry",
                "file",
                problem=f"MuJoCo can't build this arm. {' '.join(str(error).split())}",
                fix="Open the file in MuJoCo's own viewer to see what is wrong.",
            ) from None

        used: dict[str, tuple[str, str | int]] = {
            joint.name: ("joints", i) for i, joint in enumerate(profile.joints)
        }
        used[profile.gripper.joint] = ("gripper", "joint")
        for name, where in used.items():
            if name not in known:
                raise self.mistake(
                    *where,
                    problem=f"The geometry has no joint called `{name}`.",
                    fix=f"It has: {', '.join(known)}.",
                )
        spare = set(known) - set(used) - followers
        if spare:
            raise self.mistake(
                "joints",
                problem=f"The geometry also has a joint called `{min(spare)}`.",
                fix="Add it to the profile, or make it fixed in the geometry file.",
            )

        previous = 0
        for i, joint in enumerate(profile.joints):
            it = model.joint(joint.name)
            if it.type[0] != HINGE:
                raise self.mistake(
                    "joints",
                    i,
                    problem=f"`{joint.name}` slides, and only joints that turn can be used.",
                    fix="Choose an arm whose joints all turn, or make this one fixed.",
                )
            self._check_range(model, joint.name, joint.limits, "joints", i, "limits_deg")
            body = int(it.bodyid[0])
            if i and not _hangs_from(model, body, previous):
                raise self.mistake(
                    "joints",
                    i,
                    problem=f"`{joint.name}` doesn't come after `{profile.joints[i - 1].name}`.",
                    fix="List the joints in order, from the base to the gripper.",
                )
            previous = body

        unit = "mm" if model.joint(profile.gripper.joint).type[0] == SLIDE else "deg"
        if getattr(profile.gripper, f"open_{unit}") is None or (
            unit == "deg" and profile.gripper.open_mm is not None
        ):
            verb = "slides" if unit == "mm" else "turns"
            raise self.mistake(
                "gripper",
                problem=f"`{profile.gripper.joint}` {verb}, so its positions are in {unit}.",
                fix=f"Give `open_{unit}` and `closed_{unit}`.",
            )
        ends = sorted(self._finger_range)
        self._check_range(
            model, profile.gripper.joint, (ends[0], ends[1]), "gripper", f"open_{unit}"
        )

    def _check_range(
        self, model: mujoco.MjModel, name: str, wanted: tuple[float, float], *where: str | int
    ) -> None:
        joint = model.joint(name)
        low, high = joint.range
        slack = 1e-4  # the numbers were rounded when they were written down
        if joint.limited[0] and (wanted[0] < low - slack or wanted[1] > high + slack):
            scale, unit = (1000, "mm") if joint.type[0] == SLIDE else (180 / math.pi, "degrees")
            raise self.mistake(
                *where,
                problem=f"The geometry only lets `{name}` move from {low * scale:.4g} to "
                f"{high * scale:.4g} {unit}.",
                fix="Stay inside that, or correct the geometry file.",
            )


def _add_tool(place: "mujoco.MjsSite | mujoco.MjsBody", offset: Offset) -> None:
    """Mark ropaca's tool frame on the arm."""
    position, rotation = np.array(offset.xyz), frames.matrix(frames.from_rpy(*offset.rpy))
    if isinstance(place, mujoco.MjsSite):
        body, start = place.parent, frames.matrix(tuple(place.quat))
        position, rotation = place.pos + start @ position, start @ rotation
    else:
        body = place
    body.add_site(name="tool", pos=position, quat=frames.quaternion(rotation), group=5)


def _hangs_from(model: mujoco.MjModel, body: int, ancestor: int) -> bool:
    while body:
        if body == ancestor:
            return True
        body = int(model.body_parentid[body])
    return False
