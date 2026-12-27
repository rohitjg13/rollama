"""Draws a homemade arm from a few lengths that someone has measured with a ruler.

The model has simple shapes and stands straight up when all its joints are at 0. That is a pose that
anyone can see on a real arm, without knowing how its servos are mounted.
"""

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

import numpy as np
import yaml

from ropaca import APP_NAME, frames
from ropaca.kinematics import Kinematics
from ropaca.kinematics.solver import OutOfReach
from ropaca.protocol import Pose
from ropaca.robot import Robot
from ropaca.safety.obstacles import Obstacles
from ropaca.types import Array

type Kind = Literal["turn", "bend"]

# In order, from the table up. A `turn` goes around the arm's own length, and a `bend` tips it over.
SHAPES: Mapping[int, Mapping[str, Kind]] = {
    4: {"base": "turn", "shoulder": "bend", "elbow": "bend", "wrist": "bend"},
    5: {"base": "turn", "shoulder": "bend", "elbow": "bend", "wrist": "bend", "hand": "turn"},
    6: {
        "base": "turn",
        "shoulder": "bend",
        "elbow": "bend",
        "forearm": "turn",
        "wrist": "bend",
        "hand": "turn",
    },
}
GRIPPER = "gripper"
MODEL, PROFILE = "arm.xml", "profile.yaml"

# Nobody has measured how strong the arm is, or how fast it may safely go. So these are low.
PAYLOAD_G, SPEED_DPS, TOOL_SPEED = 50, 60, 0.25

# How exactly an arm that someone else has drawn has to stand up: in metres, and in radians.
UPRIGHT = 0.02


@dataclass(frozen=True)
class Sizes:
    """All in millimetres."""

    shoulder: float  # from the table up to the shoulder's axis
    upper: float  # from the shoulder's axis to the elbow's
    lower: float  # from the elbow's axis to the wrist's
    hand: float  # from the wrist's axis to the fingertips
    thick: float  # the widest part of the arm
    opening: float  # between the fingers when they are wide open


class DoesNotFit(Exception):
    """With these lengths or ends, there is no useful arm. The message is for its owner."""


@dataclass(frozen=True)
class Measured:
    """What someone found out about their arm."""

    name: str  # for commands
    display_name: str
    sizes: Sizes
    actuators: Sequence[Mapping[str, object]]  # of each joint, and then the gripper
    ends_deg: Mapping[str, tuple[float, float]]
    gripper_deg: tuple[float, float]  # how its servo stands when it is closed and open
    version: int = 1  # more if there was another arm of this name before


def draw(folder: Path, arm: Measured) -> Robot:
    """Write the arm's model and profile. Raises DoesNotFit or FileError."""
    folder.mkdir(parents=True, exist_ok=True)
    (folder / MODEL).write_text(drawing(tuple(arm.ends_deg), arm.sizes), encoding="utf-8")

    def write(home: Mapping[str, float], behind: float) -> Robot:
        text = yaml.safe_dump(_profile(arm, home, behind), sort_keys=False, allow_unicode=True)
        (folder / PROFILE).write_text(text, encoding="utf-8")
        return Robot.load(folder / PROFILE)

    # Any pose will do to search for a good one, and straight up is above the middle of the base.
    upright = {joint: min(max(0.0, low), high) for joint, (low, high) in arm.ends_deg.items()}
    far = arm.sizes.upper + arm.sizes.lower + arm.sizes.hand
    return write(_home(write(upright, far), arm.sizes), -arm.sizes.thick)


def is_like_ours(robot: Robot) -> bool:
    """Whether someone can measure this arm in the same way as one that we drew: it has the same
    joints, stands straight up when all of them are at 0, with the fingers side by side, and they
    turn the same way."""
    names = [joint.name for joint in robot.profile.joints]
    kinds = SHAPES.get(len(names), {})
    if names != list(kinds):
        return False
    kinematics, upright = Kinematics(robot), np.zeros(len(names))

    def tool(joints: Array) -> tuple[Array, Array]:
        pose = kinematics.tool(joints)
        assert pose.rotation is not None  # noqa: S101 - it always says that
        return np.array(pose.position), frames.matrix(pose.rotation)

    place, facing = tool(upright)
    if math.hypot(place[0], place[1]) > UPRIGHT:
        return False
    if min(facing[2, 2], abs(facing[1, 1])) < math.cos(UPRIGHT):
        return False
    for i, kind in enumerate(kinds.values()):
        there, turned = tool(upright + 0.1 * np.eye(len(names))[i])
        # Forward is +x. A turn is anticlockwise, seen from above.
        if kind == "bend" and there[0] <= place[0]:
            return False
        if kind == "turn" and (turned @ facing.T)[1, 0] < math.sin(0.05):
            return False
    return True


def _profile(arm: Measured, home: Mapping[str, float], behind: float) -> dict[str, Any]:
    """`behind` is how far the hand may go behind the first axis, in millimetres."""
    sizes = arm.sizes
    far = math.ceil(sizes.upper + sizes.lower + sizes.hand)
    return {
        "schema_version": 1,
        "model": arm.name,
        "profile_version": f"{arm.version}.0.0",
        "display_name": arm.display_name,
        "author": "its owner",
        "license": "CC0-1.0",
        "controller": {"backend": "firmware", "board": "esp32"},
        "geometry": {"file": MODEL, "tool_link": "tip"},
        "joints": [
            {
                "name": joint,
                "actuator": dict(actuator),
                "limits_deg": list(ends),
                "home_deg": home[joint],
                "max_speed_dps": SPEED_DPS,
            }
            for (joint, ends), actuator in zip(arm.ends_deg.items(), arm.actuators, strict=False)
        ],
        "gripper": {
            "type": "parallel",
            "joint": GRIPPER,
            "actuator": dict(arm.actuators[-1]),
            "closed_deg": arm.gripper_deg[0],
            "open_deg": arm.gripper_deg[1],
            "closed_mm": 0,
            "open_mm": sizes.opening / 2,
            "max_opening_mm": sizes.opening,
        },
        "cameras": [{"role": "front", "mount": "fixed"}],
        "limits": {
            "payload_g": PAYLOAD_G,
            "payload_source": "estimated",
            "max_tool_speed_mps": TOOL_SPEED,
            "workspace_mm": {
                "min": [-math.ceil(behind), -far, 0],
                "max": [far, far, math.ceil(far + sizes.shoulder)],
            },
        },
        "stop_mode": "hold",
    }


def drawing(joints: Sequence[str], sizes: Sizes) -> str:
    """A MuJoCo model of the arm. Metres, with the origin on the table under the first axis."""
    s = Sizes(*(length / 1000 for length in vars(sizes).values()))
    r = s.thick / 2
    # The gripper is usually slimmer than the servos, and it has to get at things on a table.
    palm, fingers = min(r, 0.015), min(0.045, 0.45 * s.hand)
    kinds = SHAPES[len(joints)]
    # How far each joint is above the one before it, and how long the part is that it moves.
    half, wrist = s.lower / 2, s.hand - fingers
    parts: dict[str, tuple[float, float]] = {
        "base": (0, s.shoulder),
        "shoulder": (s.shoulder, s.upper),
        "elbow": (s.upper, half if "forearm" in kinds else s.lower),
        "forearm": (half, half),
        "wrist": (half if "forearm" in kinds else s.lower, wrist),
        "hand": (0, 0),
    }
    lines: list[str] = []
    tail: list[str] = []
    for name, kind in kinds.items():
        up, long = parts[name]
        indent = "    " + "  " * len(tail)
        axis = "0 0 1" if kind == "turn" else "0 1 0"
        lines.append(f'{indent}<body name="{name}" pos="0 0 {up:.4f}">')
        lines.append(f'{indent}  <joint name="{name}" axis="{axis}" range="-180 180"/>')
        if name == "base":
            # From above the foot to just under the shoulder.
            lines.append(_rod(indent, r, 0.5 * long, long))
        elif name in ("shoulder", "elbow", "forearm"):
            lines.append(_rod(indent, r, r if name != "forearm" else 0, long))
        elif name == "wrist":
            lines.append(_rod(indent, palm, 0, wrist / 2))
        tail.append(f"{indent}</body>")
    inside = "    " + "  " * len(tail)
    grip = max(s.opening / 2 + 0.006, palm)
    hand = [
        f'{inside}<geom type="box" size="{palm:.4f} {grip:.4f} {wrist / 4:.4f}" '
        f'pos="0 0 {0.75 * wrist:.4f}"/>',
        *_finger(inside, GRIPPER, 1, wrist, fingers, s.opening),
        *_finger(inside, "other_finger", -1, wrist, fingers, s.opening),
        f'{inside}<site name="tip" pos="0 0 {s.hand:.4f}"/>',
    ]
    foot = f'<geom type="cylinder" size="{1.3 * r:.4f} {s.shoulder / 5:.4f}" '
    return "\n".join(
        [
            f"<!-- Drawn by {APP_NAME} from its lengths. All joints at 0 means straight up. -->",
            '<mujoco model="arm">',
            '  <compiler angle="degree"/>',
            "  <default>",
            '    <geom density="500" rgba="0.36 0.42 0.50 1"/>',
            '    <joint damping="0.3" armature="0.005"/>',
            '    <default class="finger">',
            '      <geom rgba="0.95 0.62 0.22 1" friction="1.2 0.01 0.0001"/>',
            "    </default>",
            "  </default>",
            "  <worldbody>",
            f'    {foot}pos="0 0 {s.shoulder / 5:.4f}"/>',
            *lines,
            *hand,
            *reversed(tail),
            "  </worldbody>",
            "  <equality>",
            f'    <joint joint1="other_finger" joint2="{GRIPPER}"/>',
            "  </equality>",
            "</mujoco>",
            "",
        ]
    )


def _rod(indent: str, radius: float, start: float, end: float) -> str:
    """Round at its ends, which stay `radius` away from the next axis."""
    end = max(end - radius, start + 0.001)
    return (
        f'{indent}  <geom type="capsule" size="{radius:.4f}" '
        f'fromto="0 0 {start:.4f} 0 0 {end:.4f}"/>'
    )


def _finger(
    indent: str, name: str, side: int, start: float, long: float, opening: float
) -> list[str]:
    return [
        f'{indent}<body name="{name}" pos="0 {side * 0.003:.4f} {start:.4f}">',
        f'{indent}  <joint name="{name}" type="slide" axis="0 {side} 0" '
        f'range="0 {opening / 2 + 0.002:.4f}" damping="5"/>',
        f'{indent}  <geom class="finger" type="box" size="0.008 0.003 {long / 2:.4f}" '
        f'pos="0 0 {long / 2:.4f}"/>',
        f"{indent}</body>",
    ]


def _home(robot: Robot, sizes: Sizes) -> dict[str, float]:
    """A pose to start from, in degrees: the hand in front of the arm, pointing down.

    Raises DoesNotFit if the arm can't do that, because then it can't pick anything up either.
    """
    kinematics, obstacles = Kinematics(robot), Obstacles(robot)
    far = (sizes.upper + sizes.lower) / 1000
    for high in (0.12, 0.09, 0.06):
        for part in (0.7, 0.8, 0.6, 0.9, 0.5):
            # The fingers open to the sides, as they do with the hand at 0.
            sideways = frames.pointing_down(math.pi / 2)
            pose = Pose(position=(part * far, 0, high), rotation=sideways)
            try:
                found = kinematics.reach(
                    pose,
                    robot.home,
                    tilt=math.radians(10),
                    turn=math.radians(10),
                    clear=lambda joints: obstacles(joints, 0) is None,
                )
            except OutOfReach:
                continue
            degrees = (np.round(np.degrees(found)) + 0.0).tolist()  # and never -0
            names = [joint.name for joint in robot.profile.joints]
            return dict(zip(names, degrees, strict=True))
    raise DoesNotFit(
        "With these lengths and ends, the hand can't point straight down in front of the arm, so "
        "it couldn't pick anything up from the table. Usually the wrist doesn't bend far enough "
        "forward: take the hand off its servo, and screw it on again so that it can bend further "
        "that way. The elbow or a wrong length can also be the reason."
    )
