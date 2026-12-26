import os
import shutil
import sys
from pathlib import Path

import hypothesis
import pytest

from rollama import library
from rollama.robot import Robot

# Typer looks for this when it is imported, and then writes in colour even if nobody is looking.
os.environ.pop("GITHUB_ACTIONS", None)

SKETCH = Path(__file__).parent / "arms/sketch/profile.yaml"

# How long an example takes depends on what else the computer is doing. It says nothing about
# whether the code is right.
hypothesis.settings.register_profile("rollama", deadline=None)
hypothesis.settings.load_profile("rollama")

# The sketch arm can work straight down as far as 27 cm, and pick-cube asks for 30.
SHORTER = ("radius_mm: [170, 300]", "radius_mm: [170, 250]")


def changed_skill(folder: Path, name: str, *changes: tuple[str, str], file: str) -> str:
    """The path of a copy of a built-in skill, with changes to one of its files."""
    if not (folder / name).exists():
        shutil.copytree(library.skill(name)[0], folder / name)
    path = folder / name / file
    text = path.read_text()
    for old, new in changes:
        assert text.count(old) == 1, old
        text = text.replace(old, new)
    path.write_text(text)
    return str(folder / name)


@pytest.fixture(scope="session")
def sketch() -> Robot:
    """A made-up arm, so that the tests don't depend on anyone's real one."""
    return Robot.load(SKETCH)


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    if any(item.get_closest_marker("rendering") for item in items) and not _can_draw():
        skip = pytest.mark.skip(reason="this computer can't draw with OpenGL")
        for item in items:
            if item.get_closest_marker("rendering"):
                item.add_marker(skip)


def _can_draw() -> bool:
    if os.environ.get("CI"):
        # GitHub's Macs have no OpenGL. On its Linux machines these tests must run, so that a broken
        # setup shows up as a failure and not as a quiet skip.
        return sys.platform == "linux"
    import mujoco  # not at the top, because rollama has to be first to choose how it draws

    try:
        mujoco.Renderer(mujoco.MjSpec().compile(), 16, 16).close()
    except Exception:  # each system has its own kind of error
        return False
    return True
