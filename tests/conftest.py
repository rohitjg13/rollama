from pathlib import Path

import pytest

from rollama.robot import Robot

SKETCH = Path(__file__).parent / "arms/sketch/profile.yaml"


@pytest.fixture(scope="session")
def sketch() -> Robot:
    """A made-up arm, so that the tests don't depend on anyone's real one."""
    return Robot.load(SKETCH)
