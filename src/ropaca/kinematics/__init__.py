"""Where the arm's tool is, how to get it somewhere, and how to move there smoothly."""

from ropaca.kinematics.motion import Motion, plan
from ropaca.kinematics.solver import Kinematics, OutOfReach

__all__ = ["Kinematics", "Motion", "OutOfReach", "plan"]
