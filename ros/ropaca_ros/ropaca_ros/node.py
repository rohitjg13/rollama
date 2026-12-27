"""The bridge's node: `ros2 run ropaca_ros bridge`. Everything that needs ROS is in here."""

import base64
import contextlib
import os
import threading
import time
import xml.etree.ElementTree as ElementTree
from pathlib import Path
from urllib.parse import unquote, urlparse

import rclpy
from ament_index_python.packages import PackageNotFoundError, get_package_share_directory
from control_msgs.action import ParallelGripperCommand
from controller_manager_msgs.srv import ListControllers
from rclpy.action import ActionClient
from rclpy.duration import Duration
from rclpy.executors import ExternalShutdownException
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, QoSProfile
from rclpy.time import Time
from sensor_msgs.msg import JointState
from std_msgs.msg import String
from trajectory_msgs.msg import JointTrajectory, JointTrajectoryPoint

from ropaca_ros.driving import Driving, Heard
from ropaca_ros.messages import PIECE
from ropaca_ros.offering import Offering
from ropaca_ros.server import Refused, Server, folder
from ropaca_ros.shown import ShownArm

PATIENCE = 5.0  # seconds, for others in ROS to answer
# What moves the motors of an arm that isn't there.
SIMULATORS = ("mock_components/", "fake_components/", "mujoco_ros2_control/", "gz_ros2_control/")
SIMULATORS += ("gazebo_ros2_control/", "ign_ros2_control/")


class Ros:
    """What `Driving` needs of ROS. The server calls this from threads of its own, while the node
    spins on the main one."""

    def __init__(self, node):
        self._node = node
        self._urdf, self._described = "", threading.Event()
        self._joints = {}  # of each joint: when that was, when we heard of it, and where it is
        self._publishers, self._grippers = {}, {}
        self._shown = None  # an arm of ropaca's
        once = QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL)
        node.create_subscription(String, "/robot_description", self._describe, once)
        node.create_subscription(JointState, "/joint_states", self._hear, 10)
        self._controllers = node.create_client(
            ListControllers, "/controller_manager/list_controllers"
        )

    def _describe(self, message):
        self._urdf = message.data
        self._described.set()

    def _hear(self, message):
        now = self.now()
        stamp = Time.from_msg(message.header.stamp).nanoseconds / 1e9 or now
        for name, position in zip(message.name, message.position, strict=False):
            self._joints[name] = stamp, now, position

    # --- What there is ---

    def look(self):
        if not self._described.wait(PATIENCE):
            raise Refused(
                "not_ready",
                "Nobody in ROS says what the arm looks like: /robot_description is empty. Is the "
                "arm's own launch file running?",
            )
        controllers = [
            {
                "name": each.name,
                "type": each.type,
                "joints": list(
                    dict.fromkeys(it.split("/")[0] for it in each.required_command_interfaces)
                ),
                "active": each.state == "active",
            }
            for each in self._ask(self._controllers, ListControllers.Request()).controller
        ]
        return {
            "urdf": self._urdf,
            "joints": list(self._joints),
            "controllers": controllers,
            "simulated": _is_simulated(self._urdf),
        }

    def _ask(self, client, request):
        if client.wait_for_service(PATIENCE):
            answered = threading.Event()
            future = client.call_async(request)
            future.add_done_callback(lambda _: answered.set())
            if answered.wait(PATIENCE):
                return future.result()
        raise Refused(
            "not_ready",
            f"Nobody in ROS answers at {client.srv_name}. ropaca can only move arms that use "
            "ros2_control.",
        )

    def read(self, file, start):
        if file not in self._urdf:
            raise Refused("no_such_file", f"The arm's description doesn't mention {file}.")
        address = urlparse(file)
        try:
            if address.scheme == "package":
                here = Path(get_package_share_directory(address.netloc))
                path = here / unquote(address.path).lstrip("/")
            else:
                path = Path(unquote(address.path))
            with path.open("rb") as data:
                data.seek(start)
                piece = data.read(PIECE)
                return {"data": base64.b64encode(piece).decode(), "last": not data.read(1)}
        except PackageNotFoundError:
            why = f"ROS doesn't know a package called {address.netloc}."
        except OSError as error:
            why = f"{path} can't be read: {error.strerror}."
        raise Refused("no_such_file", why)

    def others(self, controllers):
        """Nodes that publish commands for these controllers, or have a client for their actions.
        Such a client always listens to the action's feedback."""
        there = []
        for name in controllers:
            there += self._node.get_publishers_info_by_topic(_topic(name))
            for action in ("follow_joint_trajectory", "gripper_cmd"):
                feedback = f"/{name}/{action}/_action/feedback"
                there += self._node.get_subscriptions_info_by_topic(feedback)
        return self._names(there)

    def _names(self, endpoints):
        """Of the nodes that these belong to, apart from the bridge itself."""
        nodes = {f"{each.node_namespace.rstrip('/')}/{each.node_name}" for each in endpoints}
        return sorted(nodes - {self._node.get_fully_qualified_name()})

    # --- The arm ---

    def heard(self, names):
        known = {name: self._joints[name] for name in names if name in self._joints}
        if not known:
            return None
        return Heard(
            min(stamp for stamp, _, _ in known.values()),
            max(0.0, self.now() - min(when for _, when, _ in known.values())),
            {name: position for name, (_, _, position) in known.items()},
        )

    def now(self):
        return self._node.get_clock().now().nanoseconds / 1e9

    def sleep(self, seconds):
        time.sleep(seconds)

    def prepare(self, controller, follows):
        """Connect to a controller that `follow`s or that `grip`s. This can take a second, and the
        first command would come far too late."""
        if follows:
            if controller not in self._publishers:
                self._publishers[controller] = self._node.create_publisher(
                    JointTrajectory, _topic(controller), 1
                )
            until = time.monotonic() + PATIENCE
            while not self._publishers[controller].get_subscription_count():
                if time.monotonic() > until:
                    raise Refused("not_ready", f"Nobody in ROS listens to {_topic(controller)}.")
                time.sleep(0.02)
            return
        if controller not in self._grippers:
            self._grippers[controller] = ActionClient(
                self._node, ParallelGripperCommand, f"/{controller}/gripper_cmd"
            )
        if not self._grippers[controller].wait_for_server(PATIENCE):
            raise Refused("not_ready", f"The gripper's controller {controller} doesn't answer.")

    def follow(self, controller, joints, plan):
        """Times in seconds, and where these joints should be then. The last one is at rest."""
        begin = plan[0][0]
        points = [
            JointTrajectoryPoint(
                positions=[float(each) for each in positions],
                time_from_start=Duration(nanoseconds=round((at - begin) * 1e9)).to_msg(),
            )
            for at, positions in plan
        ]
        message = JointTrajectory(joint_names=list(joints), points=points)
        message.header.stamp = Time(nanoseconds=round(begin * 1e9)).to_msg()
        self._publishers[controller].publish(message)

    def grip(self, controller, joint, position):
        goal = ParallelGripperCommand.Goal()
        goal.command.name, goal.command.position = [joint], [float(position)]
        self._grippers[controller].send_goal_async(goal)

    # --- An arm of ropaca's ---

    def show(self, offer, arm):
        if there := self._names(self._node.get_publishers_info_by_topic("/joint_states")):
            raise Refused(
                "in_use",
                f"There is an arm in ROS already: {', '.join(there)} says where it is. Two arms "
                "would get mixed up, so end that one first.",
            )
        self._shown = ShownArm(offer, arm)

    def publish(self, joints, gripper):
        self._shown.publish_state(joints, gripper)

    def hide(self):
        self._shown.close()


def _topic(controller):
    return f"/{controller}/joint_trajectory"


def _is_simulated(urdf):
    """Whether nothing that ros2_control moves here is real."""
    with contextlib.suppress(ElementTree.ParseError):
        # It is what the arm's own launch file says.
        plugins = ElementTree.fromstring(urdf).findall("ros2_control/hardware/plugin")  # noqa: S314
        names = [(each.text or "").strip() for each in plugins]
        return bool(names) and all(name.startswith(SIMULATORS) for name in names)
    return False


def main():
    rclpy.init()
    node = Node("ropaca_bridge")
    ros = Ros(node)

    def talk(kind, say):
        return Offering(ros, say) if kind == "offer" else Driving(ros)

    with Server(talk, os.environ.get("ROS_DISTRO", "unknown"), folder()) as server:
        threading.Thread(target=server.serve_forever, args=(0.05,), daemon=True).start()
        node.get_logger().info(f"ropaca can connect now. Its files are in {folder()}.")
        with contextlib.suppress(KeyboardInterrupt, ExternalShutdownException):
            rclpy.spin(node)
        server.shutdown()
    rclpy.try_shutdown()


if __name__ == "__main__":
    main()
