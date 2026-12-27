"""Tells a simulation outside of ROS what the controllers want, and them where its motors are.

`start.sh` runs this for `pick.py`. One message is one line of JSON, with a place for each joint.
"""

import contextlib
import json
import socket

import rclpy
from rclpy.node import Node
from sensor_msgs.msg import JointState

ROS, SIMULATION = ("127.0.0.1", 47801), ("127.0.0.1", 47802)


class Motors(Node):
    def __init__(self):
        super().__init__("motors")
        self.line = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.line.bind(ROS)
        self.line.setblocking(False)
        self.places = self.create_publisher(JointState, "/motor_states", 10)
        self.create_subscription(JointState, "/motor_commands", self.tell, 10)
        self.create_timer(0.005, self.hear)

    def tell(self, wanted):
        message = json.dumps(dict(zip(wanted.name, wanted.position, strict=True)))
        self.line.sendto(message.encode(), SIMULATION)

    def hear(self):
        with contextlib.suppress(BlockingIOError):
            while True:
                there = json.loads(self.line.recv(65536))
                message = JointState(name=list(there), position=list(there.values()))
                message.header.stamp = self.get_clock().now().to_msg()
                self.places.publish(message)


rclpy.init()
with contextlib.suppress(KeyboardInterrupt, rclpy.executors.ExternalShutdownException):
    rclpy.spin(Motors())
