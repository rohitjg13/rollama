import math

import numpy as np
import pytest
from hypothesis import given
from hypothesis import strategies as st

from rollama import frames

angle = st.floats(-math.pi, math.pi)


@given(angle, angle, angle)
def test_a_rotation_survives_both_conversions(roll: float, pitch: float, yaw: float) -> None:
    rotation = frames.from_rpy(roll, pitch, yaw)
    turned = frames.matrix(rotation)
    assert turned @ turned.T == pytest.approx(np.eye(3), abs=1e-9)
    assert np.linalg.det(turned) == pytest.approx(1)
    assert frames.matrix(frames.quaternion(turned)) == pytest.approx(turned, abs=1e-9)


def test_rpy_turns_about_fixed_axes_in_the_order_x_y_z() -> None:
    quarter = math.pi / 2
    # x to y by the last turn, about z.
    assert frames.matrix(frames.from_rpy(0, 0, quarter)) @ [1, 0, 0] == pytest.approx([0, 1, 0])
    # Roll takes y to z, and then pitch takes z to x. The other order would leave it at z.
    turned = frames.matrix(frames.from_rpy(quarter, quarter, 0))
    assert turned @ [0, 1, 0] == pytest.approx([1, 0, 0], abs=1e-12)


@given(angle)
def test_a_tool_pointing_down(turn: float) -> None:
    down = frames.matrix(frames.pointing_down(turn))
    assert down @ [0, 0, 1] == pytest.approx([0, 0, -1], abs=1e-9)
    assert down @ [0, 1, 0] == pytest.approx([math.cos(turn), math.sin(turn), 0], abs=1e-9)
    assert np.linalg.det(down) == pytest.approx(1)
