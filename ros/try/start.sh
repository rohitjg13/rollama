#!/bin/bash
# Starts an arm in ROS whose motors are only played, and the bridge. Everything ends with Ctrl+C.
# Needs ROS, and `ropaca_ros` on its path. ROPACA_HOME says where ropaca looks for the bridge.
set -euo pipefail
cd "$(dirname "$0")"
trap 'kill $(jobs -p) 2>/dev/null; wait' EXIT
trap 'exit 1' INT TERM # or else `kill` would leave the others behind
params=$(mktemp)
urdf=$(python3 arm.py mock_components/GenericSystem)
printf 'robot_state_publisher:\n  ros__parameters:\n    robot_description: |-\n      %s\n' "$urdf" >"$params"
# Not with `ros2 run`, because that leaves them behind in the end.
program() { echo "$(ros2 pkg prefix "$1")/lib/$1/$2"; }
"$(program robot_state_publisher robot_state_publisher)" --ros-args --params-file "$params" &
"$(program controller_manager ros2_control_node)" --ros-args --params-file controllers.yaml &
ros2 run controller_manager spawner joint_state_broadcaster arm hand --param-file controllers.yaml
python3 other.py & # another program that could move the arm
python3 -m ropaca_ros.node &
echo "The arm is ready."
wait
