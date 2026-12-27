"""LeRobot itself, in the environment that `ropaca run` makes, with a model that nobody trained.

This downloads some hundred megabytes, so it only runs if ROPACA_LEARNED is set."""

import os
import subprocess
from pathlib import Path

import pytest

from policies import learned_skill
from ropaca import learned, library
from ropaca.runtime.run import Options, simulate
from ropaca.runtime.worker import Worker

pytestmark = pytest.mark.skipif(
    "ROPACA_LEARNED" not in os.environ, reason="ROPACA_LEARNED isn't set"
)

SHRINK = """
import numpy as np
from ropaca.worker.policy import shrunk
picture = np.random.default_rng(1).integers(0, 256, (480, 640, 3), np.uint8)
means = picture.reshape(240, 2, 320, 2, 3).mean((1, 3)).round().astype(np.uint8)
assert (shrunk(picture, 240, 320) == means).all()
"""


@pytest.fixture(scope="module", autouse=True)
def installed() -> None:
    if not learned.installed():
        learned.install()


@pytest.mark.rendering
def test_a_random_model_moves_a_simulated_arm(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    robot = library.arm("so101")
    folder = learned_skill(tmp_path / "skill", robot)
    script = Path(__file__).with_name("tiny_policy.py")
    subprocess.run([learned.python(), str(script), str(folder / "weights")], check=True)
    monkeypatch.setenv("TORCH_HOME", str(tmp_path / "torch"))  # where torchvision puts downloads
    said: list[str] = []
    path, skill = library.skill(str(folder))
    run = simulate("so101", robot, path, skill, {}, Options(seed=1), say=said.append)
    assert not run.invalid, run.invalid
    assert run.result is not None
    assert run.result.message == "The red cube is still on the table.", run
    assert 3 < run.seconds < 5
    print(said[1])
    assert said[1].startswith("It runs on ")
    assert not (tmp_path / "torch").exists()

    # A model for another number of joints, or with a part missing, never gets to move anything.
    config = folder / "weights/config.json"
    right = config.read_text()
    for old, new, why in (
        ('"shape": [6]', '"shape": [7]', "It takes 7 joint numbers, and skill.yaml names 6."),
        ('"n_encoder_layers": 1', '"n_encoder_layers": 2', "Missing key(s)"),
    ):
        assert old in right
        config.write_text(right.replace(old, new))
        run = simulate("so101", robot, path, skill, {}, Options(seed=1))
        assert why in run.invalid


def test_pictures_shrink_to_exact_means(tmp_path: Path) -> None:
    with Worker(tmp_path, learned.python()) as worker:
        worker.hello(180)
        env = {**os.environ, "PYTHONPATH": str(Path(worker._folder.name, "lent"))}
        subprocess.run([learned.python(), "-c", SHRINK], check=True, env=env)
