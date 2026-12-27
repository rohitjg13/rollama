"""Two nodes that could move the arm, but never do. The bridge has to notice both."""

import contextlib

import rclpy
from control_msgs.action import FollowJointTrajectory
from rclpy.action import ActionClient
from rclpy.executors import ExternalShutdownException, SingleThreadedExecutor
from rclpy.node import Node
from trajectory_msgs.msg import JointTrajectory

rclpy.init()
planner, slider = Node("some_planner"), Node("some_slider")
client = ActionClient(planner, FollowJointTrajectory, "/arm/follow_joint_trajectory")
publisher = slider.create_publisher(JointTrajectory, "/hand/joint_trajectory", 1)
executor = SingleThreadedExecutor()
with contextlib.suppress(KeyboardInterrupt, ExternalShutdownException):
    executor.spin()
