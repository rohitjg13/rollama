"""Slows a movement down where the arm would leave its line."""

from collections.abc import Sequence

import numpy as np

from ropaca.kinematics import Kinematics
from ropaca.runtime.controller import Pace
from ropaca.types import TICK, Array, RobotState

# Metres. The tool may be this far beside its line.
EXACT = 0.001

# How much of its pace the arm loses and gains in a second. It may brake hard, but a sluggish arm
# shows only later that it has become too fast again.
BRAKES, GAINS = 8.0, 1.0

# How long the arm stands and waits to get better, in seconds.
WAITS = 3.0

# How much a new reading counts. One is rough, and those of a tenth of a second together aren't.
NEW = 0.2


class Exact:
    """The pace at which an arm stays on a line: 1 is as fast as it was asked to go, 0 stands still.

    Only what the arm is beside its line counts, and not how far it is behind. Every arm is late,
    and so is what it says, but both are still on the line. An arm that leaves the line because its
    joints are late comes back when it goes slowly. One that hangs down doesn't. So in the end it
    stands still, and then the safety layer corrects that.
    """

    def __init__(self, tool: Kinematics, speed: float) -> None:
        """`speed` is the arm's share of its own limits at a pace of 1."""
        self._tool = tool
        self.pace = 1.0
        self.gave_up = False
        self.most = 0.0  # metres beside the line, as far as the arm can tell
        self._within = EXACT  # more if this arm can't do it
        # A movement uses that share of the acceleration, and only the rest is left for braking.
        robot = tool.robot
        spare = float((robot.max_accel / robot.max_speed).min()) * (1 / speed - 1)
        self._brakes, self._gains = min(BRAKES, spare) * TICK, min(GAINS, spare) * TICK
        self._beside = np.zeros(3)
        self._stood = 0.0

    def along(self, postures: Sequence[Array]) -> Pace:
        """The pace for the line through these postures, to ask for once in every tick."""
        line = np.array([self._tool.tool(joints).position for joints in postures])
        ways = np.diff(line, axis=0, append=line[-1:])
        squares = np.maximum((ways**2).sum(axis=1), 1e-12)

        def pace(state: RobotState) -> float:
            from_starts = np.array(self._tool.tool(state.joints).position) - line
            shares = np.clip((from_starts * ways).sum(axis=1) / squares, 0, 1)
            beside = from_starts - shares[:, None] * ways
            nearest = beside[np.linalg.norm(beside, axis=1).argmin()]
            self._beside = self._beside + NEW * (nearest - self._beside)
            away = float(np.linalg.norm(self._beside))
            self.most = max(self.most, away)
            return self._next(away)

        return pace

    def _next(self, away: float) -> float:
        good = away <= self._within
        if self.pace == 0 and not good:
            self._stood += TICK
            if self._stood < WAITS:
                return 0
            self.gave_up = good = True
            self._within = away + EXACT
        self._stood = 0
        self.pace = min(1.0, max(0.0, self.pace + (self._gains if good else -self._brakes)))
        return self.pace
