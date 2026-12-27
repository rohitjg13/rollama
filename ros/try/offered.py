"""Checks what programs in ROS see of a ropaca arm, and that they can move it.

    python3 offered.py ropaca ros --sim --headless --allow-moves --speed 1 --arm ARM

This runs in ROS's Python. It starts the bridge, and then the command that it gets. Nothing else in
the same ROS network may have an arm.
"""

import math
import signal
import subprocess
import sys
import time

import rclpy
from control_msgs.action import FollowJointTrajectory
from diagnostic_msgs.msg import DiagnosticArray
from rclpy.action import ActionClient
from rclpy.duration import Duration
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, QoSProfile
from ropaca_ros_interfaces.action import RunSkill
from sensor_msgs.msg import JointState
from std_msgs.msg import String
from trajectory_msgs.msg import JointTrajectoryPoint

HOME = [0, 0, 0, 90, 0]
Codes = FollowJointTrajectory.Result


class Program(Node):
    def __init__(self):
        super().__init__("some_program")
        self.heard = {}
        once = QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL)
        for kind, topic, how in (
            (JointState, "/joint_states", 10),
            (DiagnosticArray, "/diagnostics", 10),
            (String, "/robot_description", once),
        ):
            self.create_subscription(kind, topic, lambda it, to=topic: self.hear(to, it), how)
        self.arm = ActionClient(self, FollowJointTrajectory, "/ropaca_arm/follow_joint_trajectory")

        self.skills = ActionClient(self, RunSkill, "/ropaca_arm/run_skill")

    def hear(self, topic, message):
        self.heard[topic] = message

    def until(self, what, seconds=30):
        end = time.monotonic() + seconds
        while not what():
            assert time.monotonic() < end, f"Nothing happened. Heard so far: {list(self.heard)}"
            rclpy.spin_once(self, timeout_sec=0.05)

    def place(self):
        """In degrees."""
        return [math.degrees(each) for each in self.heard["/joint_states"].position[:5]]

    def move(self, *points, joints=None, cancel_after=None):
        goal = FollowJointTrajectory.Goal()
        # In an order of its own, as MoveIt may have one too.
        names = joints or list(reversed(self.heard["/joint_states"].name[:5]))
        goal.trajectory.joint_names = names
        goal.trajectory.points = [
            JointTrajectoryPoint(
                positions=[math.radians(each) for each in reversed(place)],
                time_from_start=Duration(seconds=seconds).to_msg(),
            )
            for seconds, place in points
        ]
        sent = self.arm.send_goal_async(goal)
        self.until(sent.done)
        result = sent.result().get_result_async()
        if cancel_after:
            end = time.monotonic() + cancel_after
            self.until(lambda: time.monotonic() > end)
            sent.result().cancel_goal_async()
        self.until(result.done)
        return result.result().result

    def run(self, skill, params=""):
        """The result, and what it said meanwhile."""
        heard = []
        sent = self.skills.send_goal_async(
            RunSkill.Goal(skill=skill, params=params),
            feedback_callback=lambda message: heard.append(message.feedback.text),
        )
        self.until(sent.done)
        result = sent.result().get_result_async()
        self.until(result.done, 60)
        return result.result().result, heard


def near(a, b, degrees=0.5):
    return max(abs(x - y) for x, y in zip(a, b, strict=True)) < degrees


def main():
    bridge = subprocess.Popen([sys.executable, "-m", "ropaca_ros.node"])
    time.sleep(3)
    ropaca = subprocess.Popen(sys.argv[1:])
    rclpy.init()
    me = Program()
    try:
        me.until(lambda: len(me.heard) == 3 and me.arm.server_is_ready())
        assert me.heard["/robot_description"].data.startswith("<robot")
        assert "only simulates" in me.heard["/diagnostics"].status[0].message
        assert near(me.place(), HOME), me.place()

        there = [30, 10, -10, 80, 20]
        done = me.move((1.0, [15, 5, -5, 85, 10]), (2.0, there))
        assert (done.error_code, done.error_string) == (Codes.SUCCESSFUL, ""), done
        me.until(lambda: near(me.place(), there), 1)

        done = me.move((3.0, [0, 95, 30, 60, 0]))
        assert done.error_code == Codes.INVALID_GOAL, done
        assert "seconds after it begins: The arm holds back, because" in done.error_string, done
        done = me.move((3.0, HOME), joints=["a", "b", "c", "d", "e"])
        assert done.error_code == Codes.INVALID_JOINTS, done
        assert near(me.place(), there), me.place()

        done = me.move((3.0, HOME), cancel_after=1.5)
        assert "ROS has cancelled it" in done.error_string, done
        stands = me.place()
        assert not near(stands, HOME, 3), stands
        assert not near(stands, there, 3), stands
        assert me.move((2.0, HOME)).error_code == Codes.SUCCESSFUL

        done, heard = me.run("wave", '{"times": 1}')
        assert done.success, done
        assert done.message.startswith("In simulation: "), done
        assert heard
        assert me.run("wave", '{"often": 1}')[0].code == "wrong_params"
        assert me.run("wave", "once")[0].code == "wrong_params"
        assert me.run("juggle")[0].code == "wrong_skill"

        ropaca.send_signal(signal.SIGINT)
        assert ropaca.wait(20) == 0
        me.until(lambda: not me.get_publishers_info_by_topic("/joint_states"))
        print("Everything is as it should be.")
    finally:
        for program in (ropaca, bridge):
            program.send_signal(signal.SIGINT)
            program.wait(20)
        me.destroy_node()
        rclpy.try_shutdown()


main()
