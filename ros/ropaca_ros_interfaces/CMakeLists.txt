# Only this: ROS makes action types from CMake packages, and from no others.
cmake_minimum_required(VERSION 3.20)
project(ropaca_ros_interfaces)

find_package(ament_cmake REQUIRED)
find_package(rosidl_default_generators REQUIRED)
rosidl_generate_interfaces(${PROJECT_NAME} "action/RunSkill.action")
ament_export_dependencies(rosidl_default_runtime)
ament_package()
