"""ropaca moves an arm that runs in ROS. See ros/README.md.

Nothing here needs ROS, so ropaca's own tests use it as well, with a stand-in for ROS. What such a
stand-in needs is what `node.Ros` has.
"""

import collections
import itertools
import threading

from ropaca_ros.server import Refused

TRAJECTORIES = "joint_trajectory_controller/JointTrajectoryController"
GRIPPERS = (TRAJECTORIES, "parallel_gripper_action_controller/GripperActionController")

# Seconds. A step may come this much too late or too early. If it is more, the movement is over.
LATE = 0.1
# The clocks of ropaca and ROS don't run at quite the same speed. So the plan follows the messages,
# and each of them moves it by this part of how late it is.
STEADY = 100
# Seconds after which the arm stands still for sure, even if ROS's clock does as well.
LONGEST = 5.0


# Seconds. An action takes longer to begin than a trajectory, so a gripper with those gets fewer.
GRIPS_APART = 0.1

# What ROS said last about some joints: when that was in seconds, how many have passed since, and
# where each of them is. If they were in different messages, the times are those of the oldest.
Heard = collections.namedtuple("Heard", ["time", "age", "positions"])


class Driving:
    """What one program of ropaca wants. Only one at a time gets the arm."""

    _taken = threading.Lock()

    def __init__(self, ros):
        self._ros, self._arm = ros, None

    def answer(self, message):
        kind = message["kind"]
        if kind == "look":
            return "robot", self._ros.look()
        if kind == "read":
            return "piece", self._ros.read(message["file"], message["start"])
        if kind == "use":
            return self._use(message)
        if kind in ("where", "move", "stop"):
            if self._arm is None:
                raise Refused("not_ready", "ropaca hasn't said yet which arm it wants to move.")
            return getattr(self._arm, kind)(message)
        raise Refused("unknown", f"The bridge can't do this yet: {kind}.")

    def close(self):
        """The arm brakes by itself, and nobody else gets it before it stands still."""
        if self._arm:
            self._arm.rest()
            self._arm = None
            self._taken.release()

    def _use(self, message):
        controllers = {each["name"]: each for each in self._ros.look()["controllers"]}
        self._check(controllers, message["controller"], message["joints"], (TRAJECTORIES,))
        self._check(controllers, message["gripper_controller"], [message["gripper"]], GRIPPERS)
        if self._arm:
            raise Refused("in_use", "ropaca has chosen its arm already.")
        if not self._taken.acquire(timeout=1):  # one that has just ended may need a moment
            raise Refused("in_use", "Another program of ropaca is using this arm.")
        names = message["controller"], message["gripper_controller"]
        kinds = {name: controllers[name]["type"] for name in names}
        try:
            for name, kind in kinds.items():
                self._ros.prepare(name, kind == TRAJECTORIES)
        except Refused:
            self._taken.release()
            raise
        self._arm = Arm(self._ros, message, kinds[message["gripper_controller"]])
        return "done", {}

    def _check(self, controllers, name, joints, types):
        there = controllers.get(name)
        if there is None:
            names = ", ".join(controllers) or "none"
            raise Refused("not_ready", f"ROS has no controller called {name}. There is: {names}.")
        if there["type"] not in types:
            raise Refused(
                "not_possible",
                f"{name} is a {there['type']}, and ropaca needs a {' or a '.join(types)}.",
            )
        if not there["active"]:
            raise Refused(
                "not_ready",
                f"The controller {name} isn't active. `ros2 control set_controller_state {name} "
                "active` starts it.",
            )
        if set(there["joints"]) != set(joints):
            raise Refused(
                "not_possible",
                f"{name} moves these joints: {', '.join(there['joints'])}. ropaca expected: "
                f"{', '.join(joints)}.",
            )


class Arm:
    """The joints and controllers that ropaca has chosen."""

    def __init__(self, ros, use, gripper_type):
        self._ros, self._use, self._gripper_type = ros, use, gripper_type
        self._grip = self._gripped = None  # what the gripper should do, and what it was told
        self._grip_told = 0.0  # when that was
        self._begun = None  # when step 0 came, or None if the movement is over
        self._plan = []  # what the controller follows: times, and where the joints should be

    def where(self, message):
        if self._plan and self._begun is None:
            raise Refused(
                "hardware_fault",
                "The commands came too late, so the arm has stopped. The computer may be too busy.",
            )
        names = (*self._use["joints"], self._use["gripper"])
        heard = self._ros.heard(names)
        if missing := [name for name in names if heard is None or name not in heard.positions]:
            raise Refused(
                "not_ready", f"ROS doesn't say where these joints are: {', '.join(missing)}."
            )
        *joints, gripper = (heard.positions[name] for name in names)
        others = self._ros.others((self._use["controller"], self._use["gripper_controller"]))
        fields = {"time": heard.time, "age": heard.age, "joints": joints, "gripper": gripper}
        return "here", {**fields, "others": others}

    def move(self, message):
        """Messages come a little early or late, but the controller gets the times that were
        planned. And it starts from where the last path has the arm at this moment. Everything
        happens one tick later than asked, so that each path arrives before the arm has begun to
        brake on the one before it. Without any of this, the arm would tremble."""
        now, step, tick, path = self._ros.now(), message["step"], message["tick"], message["path"]
        if step == 0:
            self._begun = now
        if self._begun is None:
            return
        late = now - (self._begun + step * tick)
        if abs(late) > LATE:
            # The arm has braked already. What is still waiting must not be caught up on: that would
            # be a movement in no time. Only a new one counts.
            self._begun = None
            return
        self._begun += late / STEADY
        here = self._planned(now) if self._plan else path[0]
        # What comes too soon can't be reached smoothly any more. The end always stays.
        points = [(now - late + i * tick, joints) for i, joints in enumerate(path, 1)]
        soon = [point for point in points if point[0] >= now + tick / 2]
        self._plan = [(now, here), *(soon or [(now + tick, path[-1])])]
        self._ros.follow(self._use["controller"], self._use["joints"], self._plan)
        self._move_gripper(message["gripper"], now, tick)

    def _move_gripper(self, position, now, tick):
        self._grip = position
        if position == self._gripped:
            return
        controller, joint = self._use["gripper_controller"], self._use["gripper"]
        if self._gripper_type == TRAJECTORIES:
            before = position if self._gripped is None else self._gripped
            plan = [(now, [before]), (now + tick, [position])]
            self._ros.follow(controller, [joint], plan)
        elif now - self._grip_told >= GRIPS_APART or not tick:
            self._ros.grip(controller, joint, position)
        else:
            return  # one of the next steps sends it, or the end
        self._gripped, self._grip_told = position, now

    def _planned(self, now):
        """Where the last path has the arm at this moment."""
        for (start, a), (end, b) in itertools.pairwise(self._plan):
            if now < end:
                part = max(0.0, now - start) / (end - start)
                return [x + part * (y - x) for x, y in zip(a, b, strict=True)]
        return self._plan[-1][1]

    def stop(self, message):
        self.rest()
        return "done", {}

    def rest(self):
        """Wait until the arm stands still. The last movement ends like that by itself."""
        if self._grip != self._gripped:
            self._move_gripper(self._grip, self._ros.now(), 0)
        waited = 0.0
        while self._plan and self._ros.now() < self._plan[-1][0] and waited < LONGEST:
            self._ros.sleep(0.01)
            waited += 0.01
        self._begun, self._plan = None, []
