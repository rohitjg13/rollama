"""An arm of ropaca's, as programs in ROS see it: a node of its own while it is on offer."""

import contextlib
import itertools
import json
import threading

from control_msgs.action import FollowJointTrajectory
from diagnostic_msgs.msg import DiagnosticArray, DiagnosticStatus, KeyValue
from rclpy.action import ActionServer, CancelResponse
from rclpy.callback_groups import ReentrantCallbackGroup
from rclpy.duration import Duration
from rclpy.executors import ExternalShutdownException, MultiThreadedExecutor
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, QoSProfile
from rclpy.time import Time
from ropaca_ros_interfaces.action import RunSkill
from sensor_msgs.msg import JointState
from std_msgs.msg import String

NAME = "ropaca_arm"
MOVES = f"/{NAME}/follow_joint_trajectory"
SKILLS = f"/{NAME}/run_skill"
SOON = 0.1  # seconds. A movement can't be planned for later than this

ESTIMATED = "Its positions are only what its servos were told. They never say where they are."
SIMULATED = "ropaca only simulates this arm."


class ShownArm(Node):
    """Close it in the end. It has threads of its own, because each movement keeps one busy."""

    def __init__(self, offer, arm):
        super().__init__(NAME)
        self._offer, self._arm = offer, arm
        self._moving = threading.Lock()
        self._names = [*offer["joints"], offer["gripper"]]
        once = QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL)
        self._states = self.create_publisher(JointState, "/joint_states", 10)
        self._health = self.create_publisher(DiagnosticArray, "/diagnostics", 10)
        self._urdf = self.create_publisher(String, "/robot_description", once)
        self._urdf.publish(String(data=offer["urdf"]))
        self.create_timer(1.0, self._tell_health)
        if offer["moves"]:
            self._servers = [
                ActionServer(
                    self,
                    kind,
                    name,
                    carry_out,
                    callback_group=ReentrantCallbackGroup(),
                    cancel_callback=lambda goal: CancelResponse.ACCEPT,
                )
                for kind, name, carry_out in (
                    (FollowJointTrajectory, MOVES, self._follow),
                    (RunSkill, SKILLS, self._run),
                )
            ]
        known = ((ESTIMATED, offer["estimated"]), (SIMULATED, offer["simulated"]))
        self._what = [text for text, true in known if true]
        for text in self._what:
            self.get_logger().warning(f"{offer['name']}: {text}")
        self._executor = MultiThreadedExecutor(num_threads=4)
        self._executor.add_node(self)
        self._thread = threading.Thread(target=self._spin, daemon=True)
        self._thread.start()

    def _spin(self):
        with contextlib.suppress(ExternalShutdownException):
            self._executor.spin()

    def close(self):
        self._executor.shutdown(timeout_sec=2)
        self._thread.join(2)
        self.destroy_node()

    def publish_state(self, joints, gripper):
        message = JointState(name=self._names, position=[*map(float, joints), float(gripper)])
        message.header.stamp = self.get_clock().now().to_msg()
        self._states.publish(message)

    def _tell_health(self):
        """ROS has no other field for the fact that a position is only a guess."""
        measured = "estimated" if self._offer["estimated"] else "measured"
        status = DiagnosticStatus(
            level=DiagnosticStatus.WARN if self._what else DiagnosticStatus.OK,
            name=f"ropaca: {self._offer['name']}",
            hardware_id=self._offer["name"],
            message=" ".join(self._what) or "Its joints say where they are.",
            values=[KeyValue(key="positions", value=measured)],
        )
        message = DiagnosticArray(status=[status])
        message.header.stamp = self.get_clock().now().to_msg()
        self._health.publish(message)

    def _order(self, goal, kind, tell=lambda text: None, **fields):
        """Let ropaca do it, one thing at a time. Returns whether that worked, a code and why not.

        Goals aren't rejected before they begin, because ROS then has no field for the reason."""
        if not self._moving.acquire(blocking=False):
            return False, "busy", "The arm is busy with something else."
        try:
            order = self._arm.order(kind, tell, **fields)
            order.wait(lambda: goal.is_cancel_requested)
        finally:
            self._moving.release()
        return order.success, order.code, order.why

    def _finish(self, goal, success, text):
        if success:
            goal.succeed()
        elif goal.is_cancel_requested:
            goal.canceled()
        else:
            goal.abort()
        self.get_logger().info(text or "ropaca has carried out a movement.")

    # --- Robot skills ---

    def _run(self, goal):
        def tell(text):
            goal.publish_feedback(RunSkill.Feedback(text=text))

        try:
            params = json.loads(goal.request.params or "{}")
            if not isinstance(params, dict):
                raise ValueError
            done = self._order(goal, "run", tell, skill=goal.request.skill, params=params)
        except ValueError:  # it isn't JSON, or has something in it that no option can be
            why = "`params` has to be a JSON object with plain values, such as "
            done = False, "wrong_params", why + '{"object": "red cube"}.'
        success, code, message = done
        self._finish(goal, success, f"{goal.request.skill}: {message}")
        return RunSkill.Result(success=success, code=code, message=message)

    # --- Movements ---

    def _follow(self, goal):
        codes, problem = FollowJointTrajectory.Result, self._problem(goal.request)
        if problem:
            success, (code, why) = False, problem
        else:
            points = self._points(goal.request.trajectory)
            success, _, why = self._order(goal, "follow", points=points)
            code = codes.SUCCESSFUL if success else codes.INVALID_GOAL
        self._finish(goal, success, why)
        return FollowJointTrajectory.Result(error_code=code, error_string=why)

    def _problem(self, goal):
        """What ropaca can't do, with its code, or None. It would be wrong to ignore any of it."""
        trajectory, joints = goal.trajectory, self._offer["joints"]
        points, count = trajectory.points, len(joints)
        if sorted(trajectory.joint_names) != sorted(joints):
            code = FollowJointTrajectory.Result.INVALID_JOINTS
            return code, f"A movement has to be for exactly these joints: {', '.join(joints)}."
        times = [Duration.from_msg(point.time_from_start).nanoseconds for point in points]
        speeds = {len(point.velocities) for point in points}
        begins = Time.from_msg(trajectory.header.stamp).nanoseconds / 1e9
        tolerances = (
            goal.path_tolerance,
            goal.component_path_tolerance,
            goal.goal_tolerance,
            goal.component_goal_tolerance,
        )
        for wrong, why in (
            (goal.multi_dof_trajectory.points, "This arm has no joints with several axes."),
            (any(tolerances), "ropaca doesn't check tolerances, so leave them out."),
            (not points, "This movement has no points."),
            (
                any(len(point.positions) != count for point in points),
                "Each point needs a position for each joint.",
            ),
            (
                speeds not in ({0}, {count}),
                "Either all points have a velocity for each joint, or none has.",
            ),
            (
                (times and times[0] < 0) or any(a >= b for a, b in itertools.pairwise(times)),
                "Each point has to be later than the one before it.",
            ),
            (
                begins > self.get_clock().now().nanoseconds / 1e9 + SOON,
                "A movement can only begin at once.",
            ),
        ):
            if wrong:
                return FollowJointTrajectory.Result.INVALID_GOAL, why
        return None

    def _points(self, trajectory):
        order = [trajectory.joint_names.index(name) for name in self._offer["joints"]]
        return [
            {
                "time": Duration.from_msg(point.time_from_start).nanoseconds / 1e9,
                "joints": [float(point.positions[i]) for i in order],
                "speeds": [float(point.velocities[i]) for i in order] if point.velocities else [],
            }
            for point in trajectory.points
        ]
