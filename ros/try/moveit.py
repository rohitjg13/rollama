"""Lets MoveIt plan movements for a homemade arm, and ropaca carry them out.

    python3 moveit.py ropaca ros --sim --headless --allow-moves --speed 1 --arm FOLDER

This runs in ROS's Python, and `draw.py` makes the folder. `config` below is all that MoveIt has to
know about an arm of ropaca's. For your own, its Setup Assistant writes the same into files.
"""

import json
import math
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ElementTree
from pathlib import Path

import rclpy
from ament_index_python.packages import get_package_prefix
from moveit_msgs.action import MoveGroup
from moveit_msgs.msg import Constraints, JointConstraint, MoveItErrorCodes
from rclpy.action import ActionClient
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, QoSProfile
from sensor_msgs.msg import JointState
from std_msgs.msg import String

ADAPTERS = "default_planning_request_adapters/"
AFTER = "default_planning_response_adapters/"
SIMPLE = "moveit_simple_controller_manager"


def srdf(urdf):
    """Which joints belong together, and which links are always so close that they don't count."""
    robot = ElementTree.fromstring(urdf)  # noqa: S314 - from ropaca
    joints = robot.findall("joint")
    parents = {it.find("child").get("link"): it.find("parent").get("link") for it in joints}
    arm = [it.get("name") for it in joints if it.get("type") == "revolute"]
    close = set()
    for link in parents:
        above = link
        for _ in range(3):
            if above := parents.get(above):
                close.add((link, above))
    close |= {(a, b) for a in parents for b in parents if a < b and parents[a] == parents[b]}
    return (
        f'<robot name="{robot.get("name")}"><group name="arm">'
        + "".join(f'<joint name="{name}"/>' for name in arm)
        + "</group>"
        + "".join(f'<disable_collisions link1="{a}" link2="{b}" reason=""/>' for a, b in close)
        + "</robot>"
    ), arm


def config(urdf):
    text, joints = srdf(urdf)
    limits = {}
    for name in joints:
        limits[name] = {"has_acceleration_limits": True, "max_acceleration": 2.0}
    return {
        "robot_description": urdf,
        "robot_description_semantic": text,
        "robot_description_planning": {"joint_limits": limits},
        "planning_pipelines": ["ompl"],
        "ompl": {
            "planning_plugins": ["ompl_interface/OMPLPlanner"],
            "request_adapters": [
                ADAPTERS + "ResolveConstraintFrames",
                ADAPTERS + "ValidateWorkspaceBounds",
                ADAPTERS + "CheckStartStateBounds",
                ADAPTERS + "CheckStartStateCollision",
            ],
            "response_adapters": [
                AFTER + "AddTimeOptimalParameterization",
                AFTER + "ValidateSolution",
            ],
        },
        "moveit_controller_manager": f"{SIMPLE}/MoveItSimpleControllerManager",
        SIMPLE: {
            "controller_names": ["ropaca_arm"],
            "ropaca_arm": {
                "type": "FollowJointTrajectory",
                "action_ns": "follow_joint_trajectory",
                "default": True,
                "joints": joints,
            },
        },
    }


class Person(Node):
    def __init__(self):
        super().__init__("some_person")
        self.urdf = self.state = None
        once = QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL)
        self.create_subscription(String, "/robot_description", self.look, once)
        self.create_subscription(JointState, "/joint_states", self.see, 10)
        self.moveit = ActionClient(self, MoveGroup, "/move_action")

    def look(self, message):
        self.urdf = message.data

    def see(self, message):
        self.state = dict(zip(message.name, message.position, strict=True))

    def until(self, what, seconds=60):
        end = time.monotonic() + seconds
        while not what():
            assert time.monotonic() < end, "Nothing happened."
            rclpy.spin_once(self, timeout_sec=0.05)

    def ask(self, goal):
        """Ask MoveIt to bring the arm to these angles, in degrees. Returns its code."""
        wanted = Constraints(
            joint_constraints=[
                JointConstraint(
                    joint_name=name,
                    position=math.radians(angle),
                    tolerance_above=0.005,
                    tolerance_below=0.005,
                    weight=1.0,
                )
                for name, angle in goal.items()
            ]
        )
        action = MoveGroup.Goal()
        action.request.group_name = "arm"
        action.request.goal_constraints = [wanted]
        action.request.allowed_planning_time = 5.0
        action.request.max_velocity_scaling_factor = 0.8
        action.request.max_acceleration_scaling_factor = 1.0
        sent = self.moveit.send_goal_async(action)
        self.until(sent.done)
        result = sent.result().get_result_async()
        self.until(result.done)
        return result.result().result.error_code.val

    def is_at(self, goal):
        off = (abs(math.degrees(self.state[name]) - angle) for name, angle in goal.items())
        return max(off) < 1


def main():
    programs = [subprocess.Popen([sys.executable, "-m", "ropaca_ros.node"])]
    time.sleep(3)
    programs.append(subprocess.Popen(sys.argv[1:]))
    rclpy.init()
    me = Person()
    try:
        me.until(lambda: me.urdf and me.state)
        file = Path(tempfile.mkdtemp()) / "moveit.yaml"
        file.write_text(json.dumps({"/**": {"ros__parameters": config(me.urdf)}}))  # it is YAML too
        package = "moveit_ros_move_group"
        program = f"{get_package_prefix(package)}/lib/{package}/move_group"
        programs.append(subprocess.Popen([program, "--ros-args", "--params-file", str(file)]))
        me.until(me.moveit.server_is_ready)

        for goal in (
            {"base": 40, "shoulder": 20, "elbow": 60, "wrist": 60, "hand": 30},
            {"base": -40, "shoulder": 0, "elbow": 80, "wrist": 90, "hand": 0},
        ):
            assert me.ask(goal) == MoveItErrorCodes.SUCCESS
            me.until(lambda goal=goal: me.is_at(goal), 2)

        # MoveIt doesn't know that there is a table. ropaca does.
        under = {"base": 0, "shoulder": 80, "elbow": 60, "wrist": 0, "hand": 0}
        assert me.ask(under) == MoveItErrorCodes.CONTROL_FAILED
        assert me.is_at(goal), "It moved."
        print("MoveIt moves the arm, and ropaca keeps it off the table.")
    finally:
        for program in reversed(programs):
            program.terminate()
            program.wait(20)
        me.destroy_node()
        rclpy.try_shutdown()


main()
