"""LeRobot itself, in the environment that `ropaca run` makes, with a model that nobody trained.

This downloads some hundred megabytes, so it only runs if ROPACA_LEARNED is set."""

import os
import subprocess
import time
from collections.abc import Callable
from pathlib import Path

import pytest

from policies import hand_skill, learned_skill
from ropaca import learned, library
from ropaca.runtime.run import Options, simulate
from ropaca.runtime.worker import Worker
from ropaca.schemas import LearnedSkill
from terminal import Terminal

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
    if not (learned.installed(training=True) or learned.too_new()):
        learned.install_training()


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


@pytest.mark.rendering
def test_a_random_model_that_only_knows_the_hand_moves_three_arms(tmp_path: Path) -> None:
    folder = hand_skill(tmp_path / "skill", library.arm("so101"))
    script = Path(__file__).with_name("tiny_policy.py")
    subprocess.run([learned.python(), str(script), str(folder / "weights"), "hand"], check=True)
    path, skill = library.skill(str(folder))
    for arm in ("so101", "panda", "gen3lite"):
        run = simulate(arm, library.arm(arm), path, skill, {}, Options(seed=1, device="cpu"))
        assert not run.invalid, run.invalid
        assert run.result is not None
        assert run.result.message == "The red cube is still on the table.", run


@pytest.mark.rendering
@pytest.mark.skipif("learned.too_new()", reason="LeRobot can't record with this Python here")
def test_recording_and_training(tmp_path: Path, start: Callable[..., Terminal]) -> None:
    """With the keyboard, and then for two steps, which is enough to run and nothing more."""
    program = start(
        *("record", "Reach forward", "--out", str(tmp_path / "examples")),
        *("--sim", "--arm", "so101", "--headless", "--episodes", "2"),
    )
    program.until("Tab          the next joint", 120)
    for number in range(2):
        until = time.monotonic() + 2
        while time.monotonic() < until:
            program.type("\x1b[C")
            time.sleep(0.04)
        program.type("\n")
        if number == 0:
            program.until("Reset the environment")
            program.type("h")
            time.sleep(2)
            program.type("\n")
            program.until("Recording episode 1")
    assert program.ends(60) == 0, program.shown
    assert "has 2 simulated examples" in program.shown

    skill = learned_skill(tmp_path / "skill", library.arm("so101"))
    script = Path(__file__).with_name("tiny_policy.py")
    subprocess.run([learned.python(), str(script), str(skill / "weights")], check=True)
    program = start(
        *("finetune", str(skill), "--data", str(tmp_path / "examples"), "--arm", "so101"),
        *("--steps", "2", "--device", "cpu", "--out", str(tmp_path / "mine")),
    )
    program.until("Run it here and now?")
    assert "It goes on from the weights" in program.shown
    program.type("y\n")
    assert program.ends(300) == 0, program.shown
    path, mine = library.skill(str(tmp_path / "mine"))
    assert isinstance(mine, LearnedSkill)
    assert (mine.trained_on.episodes, mine.trained_on.simulated) == (2, True)
    run = simulate("so101", library.arm("so101"), path, mine, {}, Options(seed=1))
    assert not run.invalid, run.invalid


def test_pictures_shrink_to_exact_means(tmp_path: Path) -> None:
    with Worker(tmp_path, learned.python()) as worker:
        worker.hello(180)
        env = {**os.environ, "PYTHONPATH": str(Path(worker._folder.name, "lent"))}
        subprocess.run([learned.python(), "-c", SHRINK], check=True, env=env)
