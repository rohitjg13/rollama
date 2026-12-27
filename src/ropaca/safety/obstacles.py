"""Where an arm may be: inside its limits and workspace, and clear of the table and itself."""

import itertools

import mujoco
import numpy as np

from ropaca.robot import PREFIX, TOOL, Robot
from ropaca.schemas import FileError
from ropaca.types import Array

# No real joint is exact, so the parts of an arm stay some distance apart, in metres. Beside a joint
# many arms have parts that almost touch by design. There, and only there, less will do: enough that
# they still don't touch if every joint is this many radians off, but never less than the first one.
OFF = np.radians(1)
SELF_LEAST, SELF_MARGIN = 0.001, 0.005
# The hand has to work right above the table, so only the hand may come close to it.
TABLE_MARGIN = 0.010
HAND_TABLE_MARGIN = 0.002

# Two parts that share a joint are drawn close together there, or even inside each other. If they
# are this close at home, they meet by design, and the joint's own limits have to do the rest.
JOINED = 0.010

# Numbers that should be equal can differ by this much after a calculation.
ROUNDING = 1e-9

TABLE = "table"
SIDES = (("back", "front"), ("right", "left"), ("bottom", "top"))
BOX, MESH = mujoco.mjtGeom.mjGEOM_BOX, mujoco.mjtGeom.mjGEOM_MESH
CORNERS: Array = np.array(list(itertools.product((-1, 1), repeat=3)), dtype=float)


class Obstacles:
    """Call it with a posture. It says why the arm may not be like that, or None if it may.

    The answer goes after "because", as in "the hand would touch the table". Two threads can't use
    the same one at once.
    """

    def __init__(self, robot: Robot) -> None:
        self.robot = robot
        self.low, self.high = np.array(robot.profile.limits.workspace)
        self.model = self._build()
        self.tool: int = self.model.site(TOOL).id
        self._data = mujoco.MjData(self.model)
        if why := self(robot.home, 0):
            raise robot.mistake(
                "joints",
                problem=f"The arm's home pose isn't safe, because {why}.",
                fix="Correct `home_deg`, the workspace or the geometry.",
            )

    def __call__(self, joints: Array, gripper: float) -> str | None:
        robot = self.robot
        if np.shape(joints) != robot.home.shape or not np.isfinite([*joints, gripper]).all():
            return "that isn't a posture of this arm"
        for joint, angle in zip(robot.profile.joints, joints, strict=True):
            low, high = joint.limits
            if not low - ROUNDING <= angle <= high + ROUNDING:
                low, high = joint.limits_deg
                return f"the {_plain(joint.name)} only goes from {low:g} to {high:g} degrees"
        if not -ROUNDING <= gripper <= 1 + ROUNDING:
            return f"the gripper is {'open' if gripper > 1 else 'closed'} further than it may be"

        data = self._data
        data.qpos[:] = robot.qpos(joints, gripper)
        mujoco.mj_kinematics(self.model, data)
        mujoco.mj_collision(self.model, data)
        if data.ncon:
            mujoco.mj_comPos(self.model, data)  # mj_jac reads its results
        if close := [contact for contact in data.contact if self._too_close(contact)]:
            contact = min(close, key=lambda contact: float(contact.dist))
            # The part further along the arm comes first, because that is what usually moves.
            far, near = sorted(contact.geom, key=lambda i: -self.model.geom_bodyid[i])
            return f"{self._name(far)} would touch {self._name(near)}"
        for x, low, high, sides in zip(
            data.site_xpos[self.tool], self.low, self.high, SIDES, strict=True
        ):
            if not low - ROUNDING <= x <= high + ROUNDING:
                return f"the tool would leave its workspace at the {sides[bool(x > high)]}"
        return None

    def _too_close(self, contact: mujoco.MjContact) -> bool:
        if self.model.geom(TABLE).id in contact.geom:
            return True
        # How far each joint moves one part along the other, per radian, in any direction. A
        # corner beside the nearest point may be the one that swings in.
        one, other = np.zeros((2, 3, self.model.nv))
        for slopes, geom in zip((one, other), contact.geom, strict=True):
            body = self.model.geom_bodyid[geom]
            mujoco.mj_jac(self.model, self._data, slopes, None, contact.pos, body)
        moved = OFF * np.linalg.norm(one - other, axis=0).sum()
        return bool(contact.dist < max(SELF_LEAST, moved))

    def _name(self, geom: int) -> str:
        body = self.model.geom_bodyid[geom]
        if geom == self.model.geom(TABLE).id:
            return "the table"
        if body in self._hand:
            return "the hand"
        if not self.model.body_weldid[body]:
            return "the base"
        return f"the {_plain(self.model.body(body).name.removeprefix(PREFIX)) or 'arm'}"

    def _build(self) -> mujoco.MjModel:
        """The arm on a table, where a contact means that two things are too close."""
        scene = mujoco.MjSpec()
        scene.worldbody.add_geom(name=TABLE, type=mujoco.mjtGeom.mjGEOM_PLANE, size=(1, 1, 1))
        self.robot.add_to(scene)
        for pair in list(scene.pairs):
            scene.delete(pair)  # the model's own, which are meant for simulating
        model: mujoco.MjModel = scene.compile()

        # The hand is everything that the arm's last joint carries. Only the gripper moves its parts
        # against each other, and closed fingers touch by design.
        self._hand = {int(model.joint(self.robot.joints[-1]).bodyid[0])}
        for body in range(model.nbody):  # a body always comes after the one that carries it
            if model.body_parentid[body] in self._hand:
                self._hand.add(body)

        data = mujoco.MjData(model)
        data.qpos[:] = self.robot.qpos(self.robot.home, 0)
        mujoco.mj_kinematics(model, data)
        names = self._name_shapes(scene, model)
        # Solid shapes are often rounder than the real parts. Where two of them overlap in ordinary
        # postures, whoever made the model has said that the two parts can't really touch.
        never = {frozenset((pair.bodyname1, pair.bodyname2)) for pair in scene.excludes}
        parts = [model.body(body).name for body in model.geom_bodyid]
        for a, b in itertools.combinations(self._solid(model), 2):
            if {parts[a], parts[b]} in never:
                continue
            if margin := self._margin(model, data, a, b):
                # With a gap, MuJoCo only reports the contact and doesn't work out its forces.
                scene.add_pair(geomname1=names[a], geomname2=names[b], margin=0, gap=margin)
        return scene.compile()

    def _name_shapes(self, scene: mujoco.MjSpec, model: mujoco.MjModel) -> list[str]:
        """Give each shape a name for the pairs, and turn boxes into meshes.

        MuJoCo's own routine for two boxes misses some that are closer than the margin. The one for
        meshes doesn't.
        """
        names = []
        for i, shape in enumerate(list(scene.geoms)):
            shape.contype = shape.conaffinity = 0  # only the pairs count
            shape.name = shape.name or f"shape {i}"
            if shape.name != TABLE and model.geom_type[i] == BOX:
                name = f"box {i}"
                scene.add_mesh(name=name, uservert=(CORNERS * model.geom_size[i]).ravel())
                shape = shape.parent.add_geom(
                    scene.default,  # not the arm's own style, which may name a material
                    name=name,
                    type=MESH,
                    meshname=name,
                    pos=model.geom_pos[i],
                    quat=model.geom_quat[i],
                    contype=0,
                    conaffinity=0,
                )
            names.append(shape.name)
        return names

    def _solid(self, model: mujoco.MjModel) -> list[int]:
        """What the arm can hit things with. If a part has nothing solid, how it looks counts."""
        table = model.geom(TABLE).id
        collides = (model.geom_contype | model.geom_conaffinity) != 0
        body = model.geom_bodyid
        shapes = [
            i for i in range(model.ngeom) if collides[i] or not collides[body == body[i]].any()
        ]
        # MuJoCo leaves out what a URDF file only gives a shape to look at. If nothing is left of a
        # part, it would pass through everything, and nobody would know.
        there = {int(model.body_weldid[body[i]]) for i in shapes if i != table}
        for joint in range(model.njnt):
            part = int(model.body_weldid[model.jnt_bodyid[joint]])
            if part not in there:
                name = model.joint(joint).name.removeprefix(PREFIX)
                raise self._shapeless(f"The part that `{name}` moves")
        if 0 not in there:
            raise self._shapeless("The base")
        return shapes

    def _margin(self, model: mujoco.MjModel, data: mujoco.MjData, a: int, b: int) -> float:
        """How far apart two shapes have to stay. Nothing if they can't or may always touch."""
        bodies = model.geom_bodyid[[a, b]]
        near, far = sorted(model.body_weldid[bodies])  # what can't move against each other is one
        if near == far or self._hand.issuperset(bodies):
            return 0
        share_a_joint = model.body_weldid[model.body_parentid[far]] == near
        if share_a_joint and mujoco.mj_geomDistance(model, data, a, b, JOINED, None) < JOINED:
            return 0
        if model.geom(TABLE).id not in (a, b):
            return SELF_MARGIN
        return HAND_TABLE_MARGIN if far in self._hand else TABLE_MARGIN

    def _shapeless(self, part: str) -> FileError:
        return self.robot.mistake(
            "geometry",
            "file",
            problem=f"{part} has no solid shape, so nothing would keep it from hitting things.",
            fix="Give it a collision shape. A simple box or capsule will do.",
        )


def _plain(name: str) -> str:
    return name.replace("_", " ")
