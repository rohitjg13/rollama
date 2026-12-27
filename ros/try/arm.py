"""Two arms that the bridge is tested with, and their motors in ros2_control.

    python3 arm.py PLUGIN FOLDER [ARM]

This writes what ROS needs to start one into FOLDER. ARM is a folder from `draw.py`. Without it, the
arm is the one in tests/arms/sketch. PLUGIN plays the motors.
"""

import json
import math
import sys
import xml.etree.ElementTree as ElementTree
from pathlib import Path

# Each joint with its kind, where it is on the link before it, its axis, how far it goes and where
# it begins, and the shape of the link that it moves.
JOINTS = {
    "waist": ("revolute", "0 0 0.045", "0 0 1", (-150, 150), 0, "cylinder 0.03 0.045 0 0 0.0225"),
    "shoulder": ("revolute", "0 0 0.055", "-1 0 0", (-60, 100), 0, "cylinder 0.014 0.11 0 0 0.065"),
    "elbow": ("revolute", "0 0 0.13", "-1 0 0", (-90, 100), 0, "along_y 0.012 0.103 0 0.0635 0"),
    "wrist": ("revolute", "0 0.13 0", "-1 0 0", (-100, 120), 90, "along_y 0.011 0.018 0 0.009 0"),
    "roll": ("revolute", "0 0.03 0", "0 1 0", (-170, 170), 0, "box 0.072 0.02 0.022 0 0.012 0"),
    "left_finger": (
        "prismatic",
        "0.003 0.022 0",
        "1 0 0",
        (0, 0.032),
        0,
        "box 0.006 0.048 0.016 0 0.024 0",
    ),
    "right_finger": (
        "prismatic",
        "-0.003 0.022 0",
        "-1 0 0",
        (0, 0.032),
        0,
        "box 0.006 0.048 0.016 0 0.024 0",
    ),
}


def urdf(plugin):
    foot = f'<link name="world"/><link name="foot">{_shape("cylinder 0.045 0.04 0 0 0.02")}</link>'
    links, parent = [foot], "foot"
    links.append(
        '<joint name="stands" type="fixed"><parent link="world"/><child link="foot"/>'
        '<origin xyz="0 0.03 0.01"/></joint>'
    )
    for name, (kind, place, axis, ends, _, shape) in JOINTS.items():
        turns = kind == "revolute"
        low, high = (math.radians(end) if turns else end for end in ends)
        follows = '<mimic joint="left_finger"/>' if name == "right_finger" else ""
        links.append(
            f'<link name="{name}_link">{_shape(shape)}</link><joint name="{name}" type="{kind}">'
            f'<parent link="{parent}"/><child link="{name}_link"/><origin xyz="{place}"/>'
            f'<axis xyz="{axis}"/><limit lower="{low:.6f}" upper="{high:.6f}" velocity="3" '
            f'effort="10"/>{follows}</joint>'
        )
        if turns:
            parent = f"{name}_link"
    starts = {name: math.radians(start) for name, (*_, start, _) in JOINTS.items()}
    return with_motors(f'<robot name="sketch">{"".join(links)}</robot>', plugin, starts)


def with_motors(text, plugin, starts):
    """One for each joint that doesn't follow another. `starts` says where they begin."""
    robot = ElementTree.fromstring(text)  # noqa: S314 - we have just written it
    control = ElementTree.SubElement(robot, "ros2_control", name="motors", type="system")
    hardware = ElementTree.SubElement(control, "hardware")
    ElementTree.SubElement(hardware, "plugin").text = plugin
    for topic in ("commands", "states"):  # for a plugin that leaves the motors to someone else
        name = f"joint_{topic}_topic"
        ElementTree.SubElement(hardware, "param", name=name).text = f"/motor_{topic}"
    for name in moving(robot):
        joint = ElementTree.SubElement(control, "joint", name=name)
        ElementTree.SubElement(joint, "command_interface", name="position")
        state = ElementTree.SubElement(joint, "state_interface", name="position")
        start = ElementTree.SubElement(state, "param", name="initial_value")
        start.text = f"{starts.get(name, 0):.6f}"
    return ElementTree.tostring(robot, encoding="unicode")


def moving(robot):
    return [
        joint.get("name")
        for joint in robot.findall("joint")
        if joint.get("type") != "fixed" and joint.find("mimic") is None
    ]


def controllers(text):
    """One for the arm, and one for the last joint, which is the gripper."""
    *arm, gripper = moving(ElementTree.fromstring(text))  # noqa: S314 - as above
    follows = "joint_trajectory_controller/JointTrajectoryController"
    there = {"command_interfaces": ["position"], "state_interfaces": ["position"]}
    manager = {
        "update_rate": 100,
        "joint_state_broadcaster": {"type": "joint_state_broadcaster/JointStateBroadcaster"},
        "arm": {"type": follows},
        "hand": {"type": follows},
    }
    return {
        "controller_manager": {"ros__parameters": manager},
        "arm": {"ros__parameters": {"joints": arm, **there}},
        "hand": {"ros__parameters": {"joints": [gripper], **there}},
    }


def _shape(text):
    kind, *numbers = text.split()
    size, place = numbers[:-3], " ".join(numbers[-3:])
    turned = ' rpy="1.570796 0 0"' if kind == "along_y" else ""
    if kind == "box":
        geometry = f'<box size="{" ".join(size)}"/>'
    else:
        geometry = f'<cylinder radius="{size[0]}" length="{size[1]}"/>'
    return f'<collision><origin xyz="{place}"{turned}/><geometry>{geometry}</geometry></collision>'


if __name__ == "__main__":
    plugin, folder, *drawn = sys.argv[1], *map(Path, sys.argv[2:])
    if drawn:
        starts = json.loads((drawn[0] / "home.json").read_text())
        text = with_motors((drawn[0] / "arm.urdf").read_text(), plugin, starts)
    else:
        text = urdf(plugin)
    described = {"robot_state_publisher": {"ros__parameters": {"robot_description": text}}}
    (folder / "description.yaml").write_text(json.dumps(described))  # which is YAML as well
    (folder / "controllers.yaml").write_text(json.dumps(controllers(text)))
