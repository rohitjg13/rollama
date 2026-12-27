"""Prints the URDF of the arm that the bridge is tested with: the one in tests/arms/sketch, but
moved by ros2_control. The name of what plays the motors comes as an argument."""

import sys

JOINTS = {  # how far each one turns, in radians, and where it begins
    "waist": (-2.618, 2.618, 0.0),
    "shoulder": (-1.048, 1.746, 0.0),
    "elbow": (-1.571, 1.746, 0.0),
    "wrist": (-1.746, 2.095, 1.5707963),
    "roll": (-2.968, 2.968, 0.0),
    "left_finger": (0.0, 0.03, 0.0),
}

links, control, parent = ['<link name="base"/>'], [], "base"
for name, (low, high, start) in JOINTS.items():
    kind = "prismatic" if name == "left_finger" else "revolute"
    links.append(
        f'<link name="{name}_link"/><joint name="{name}" type="{kind}"><parent link="{parent}"/>'
        f'<child link="{name}_link"/><axis xyz="0 1 0"/>'
        f'<limit lower="{low}" upper="{high}" velocity="3" effort="10"/></joint>'
    )
    control.append(
        f'<joint name="{name}"><command_interface name="position"/><state_interface '
        f'name="position"><param name="initial_value">{start}</param></state_interface></joint>'
    )
    parent = f"{name}_link"
print(
    f'<robot name="sketch">{"".join(links)}<ros2_control name="motors" type="system"><hardware>'
    f"<plugin>{sys.argv[1]}</plugin></hardware>{''.join(control)}</ros2_control></robot>"
)
