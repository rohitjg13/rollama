#!/bin/bash
# Starts an arm in ROS whose motors are only played, and the bridge. Everything ends with Ctrl+C.
# usage: start.sh [ARM]    ARM is a folder from draw.py, for an arm whose motors pick.py simulates.
# Needs ROS, and `ropaca_ros` on its path. ROPACA_HOME says where ropaca looks for the bridge.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
trap 'kill $(jobs -p) 2>/dev/null; wait' EXIT
trap 'exit 1' INT TERM # or else `kill` would leave the others behind
files=$(mktemp -d)
plugin=mock_components/GenericSystem
if [ $# -gt 0 ]; then
  plugin=${PLUGIN:-joint_state_topic_hardware_interface/JointStateTopicSystem}
  python3 "$here/motors.py" &
fi
python3 "$here/arm.py" "$plugin" "$files" "$@"
# Not with `ros2 run`, because that leaves them behind in the end.
program() { echo "$(ros2 pkg prefix "$1")/lib/$1/$2"; }
"$(program robot_state_publisher robot_state_publisher)" --ros-args --params-file "$files/description.yaml" &
"$(program controller_manager ros2_control_node)" --ros-args --params-file "$files/controllers.yaml" &
ros2 run controller_manager spawner joint_state_broadcaster arm hand --param-file "$files/controllers.yaml"
python3 "$here/other.py" & # another program that could move the arm
python3 -m ropaca_ros.node &
echo "The arm is ready."
wait
