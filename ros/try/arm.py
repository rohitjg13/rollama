"""The URDF of the arm that the bridge is tested with. It is the one in tests/arms/sketch, but its
joints are moved by ros2_control. `python3 arm.py PLUGIN` prints it, with this plugin as motors."""

import math
import sys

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
    links, control, parent = [foot], [], "foot"
    links.append(
        '<joint name="stands" type="fixed"><parent link="world"/><child link="foot"/>'
        '<origin xyz="0 0.03 0.01"/></joint>'
    )
    for name, (kind, place, axis, ends, start, shape) in JOINTS.items():
        turns = kind == "revolute"
        low, high = (math.radians(end) if turns else end for end in ends)
        follows = '<mimic joint="left_finger"/>' if name == "right_finger" else ""
        links.append(
            f'<link name="{name}_link">{_shape(shape)}</link><joint name="{name}" type="{kind}">'
            f'<parent link="{parent}"/><child link="{name}_link"/><origin xyz="{place}"/>'
            f'<axis xyz="{axis}"/><limit lower="{low:.6f}" upper="{high:.6f}" velocity="3" '
            f'effort="10"/>{follows}</joint>'
        )
        if not follows:
            control.append(
                f'<joint name="{name}"><command_interface name="position"/><state_interface '
                f'name="position"><param name="initial_value">{math.radians(start):.6f}</param>'
                "</state_interface></joint>"
            )
        if turns:
            parent = f"{name}_link"
    return (
        f'<robot name="sketch">{"".join(links)}<ros2_control name="motors" type="system"><hardware>'
        f"<plugin>{plugin}</plugin></hardware>{''.join(control)}</ros2_control></robot>"
    )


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
    print(urdf(sys.argv[1]))
