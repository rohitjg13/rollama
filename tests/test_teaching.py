"""Recording and training, with programs that only pretend to be LeRobot's."""

import json
import sys
from pathlib import Path
from typing import Any

import numpy as np
import pytest
import yaml
from typer.testing import CliRunner, Result

from policies import hand_skill, learned_skill
from ropaca import cameras, learned, library, own
from ropaca.cli import app, commands, teaching
from ropaca.robot import Robot
from ropaca.schemas import LearnedSkill
from servos import ServoArm

pytestmark = pytest.mark.usefixtures("home")

# Leaves behind what the real ones do, as far as ropaca looks at it.
FAKE = """\
#!{python}
import importlib.metadata, importlib.util, json, os, sys
from pathlib import Path

said = dict(word[2:].split("=", 1) for word in sys.argv[1:])
plugins = [each.metadata["Name"] for each in importlib.metadata.distributions()]
Path({log!r}).write_text(json.dumps({{
    "said": said,
    "offline": os.environ.get("HF_HUB_OFFLINE"),
    "plugin": "lerobot_robot_ropaca" in plugins
    and bool(importlib.util.find_spec("lerobot_robot_ropaca")),
}}))
if "record" in sys.argv[0]:
    folder, episodes = Path(said["dataset.root"]), {episodes}
    file = folder / "meta/info.json"
    if said["resume"] == "true":
        episodes += json.loads(file.read_text())["total_episodes"]
    file.parent.mkdir(parents=True, exist_ok=True)
    kind = "ropaca_" + said["robot.arm"] + ("_simulated" if "robot.sim" in said else "")
    names = [name + ".pos" for name in {names}]
    numbers = {{"names": names, "shape": [len(names)]}}
    file.write_text(json.dumps({{
        "codebase_version": "v3.0", "robot_type": kind, "fps": int(said["dataset.fps"]),
        "total_episodes": episodes, "total_frames": 50 * episodes,
        "features": {{
            "action": numbers, "observation.state": numbers,
            "observation.images.front": {{"shape": [240, 320, 3]}},
        }},
    }}))
else:
    at = Path(said.get("output_dir", "")) / "checkpoints/last"
    if "config_path" in said:
        at = Path(said["config_path"]).parents[1]
    (at / "pretrained_model").mkdir(parents=True, exist_ok=True)
    (at / "training_state").mkdir(exist_ok=True)
    for name in ("model.safetensors", "policy_preprocessor.json"):
        (at / "pretrained_model" / name).write_text("{{}}")
    (at / "pretrained_model/config.json").write_text('{{"pretrained_path": "/home/me/secret"}}')
    if "config_path" not in said:
        root = {{"dataset": {{"root": said["dataset.root"]}}}}
        (at / "pretrained_model/train_config.json").write_text(json.dumps(root))
    done = {{"step": int(said["steps"]) // {divided}}}
    (at / "training_state/training_step.json").write_text(json.dumps(done))
sys.exit({code})
"""
JOINTS = ["shoulder_pan", "shoulder_lift", "elbow_flex", "wrist_flex", "wrist_roll", "gripper"]


class LeRobot:
    """What its programs do, and what they were told."""

    def __init__(self, folder: Path) -> None:
        self.folder, self.log = folder, folder / "log.json"
        self.acts()

    def acts(
        self, *, code: int = 0, episodes: int = 3, names: list[str] = JOINTS, divided: int = 1
    ) -> None:
        for name in ("lerobot-record", "lerobot-train"):
            program = self.folder / name
            program.write_text(
                FAKE.format(
                    python=sys.executable, log=str(self.log), code=code, episodes=episodes,
                    names=names, divided=divided,
                )
            )  # fmt: skip
            program.chmod(0o755)

    @property
    def heard(self) -> dict[str, Any]:
        log: dict[str, Any] = json.loads(self.log.read_text())
        self.log.unlink()
        assert log["offline"] == "1"
        assert log["plugin"]
        said: dict[str, Any] = log["said"]
        return said


@pytest.fixture
def lerobot(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> LeRobot:
    if sys.platform == "win32":
        pytest.skip("on Windows, a script can't play a program of LeRobot's")
    monkeypatch.setattr(commands, "_needs_a_keyboard", lambda: None)
    monkeypatch.setattr(learned, "installed", lambda **options: True)
    monkeypatch.setattr(learned, "program", lambda name: str(tmp_path / name))
    monkeypatch.chdir(tmp_path)
    return LeRobot(tmp_path)


def ropaca(*words: str) -> Result:
    return CliRunner().invoke(app, words)


def record(*more: str) -> Result:
    return ropaca("record", "Pick up the cube", "--out", "cubes", *more)


# --- Recording ---


def test_what_is_recorded_stays_here(lerobot: LeRobot) -> None:
    done = record("--sim", "--headless")
    assert done.exit_code == 0, done.output
    assert "its table is empty" in done.output
    assert "cubes has 3 simulated examples, 5.0 seconds each on average." in done.output
    said = lerobot.heard
    assert said["dataset.push_to_hub"] == "false"
    assert said["dataset.single_task"] == "Pick up the cube"
    assert said["teleop.type"] == "ropaca_keys"
    assert said["robot.sim"] == "true"
    assert said["robot.fps"] == said["dataset.fps"] == "10"
    assert said["resume"] == "false"

    # More on another day
    done = record("--sim", "--headless", "--leader", "/dev/leader")
    assert "cubes has 3 already" in done.output
    assert "cubes has 6 simulated examples" in done.output
    said = lerobot.heard
    assert said["resume"] == "true"
    assert said["teleop.type"] == "so101_leader"
    assert said["teleop.port"] == "/dev/leader"
    assert said["robot.follow_from_here"] == "true"


def test_an_empty_recording_leaves_nothing_behind(lerobot: LeRobot, tmp_path: Path) -> None:
    lerobot.acts(code=130, episodes=0)
    done = record("--sim")
    assert done.exit_code == 130
    assert "Nothing was recorded." in done.output
    assert not (tmp_path / "cubes").exists()

    (tmp_path / "cubes").mkdir()
    (tmp_path / "cubes/mine.txt").touch()
    lerobot.log.unlink()
    assert record("--sim").exit_code == 2
    assert (tmp_path / "cubes/mine.txt").exists()
    assert not lerobot.log.exists()


def test_what_has_to_be_right_before(lerobot: LeRobot) -> None:
    done = record()
    assert done.exit_code == 4
    assert "No real SO-101 is set up on this computer." in done.output
    done = record("--sim", "--arm", "panda", "--leader", "/dev/leader")
    assert done.exit_code == 3
    assert "has other joints than a Franka Panda" in done.output
    assert not lerobot.log.exists()


@pytest.mark.parametrize("bright", [10, 90])
def test_the_camera_of_a_real_arm(
    lerobot: LeRobot, arm: ServoArm, monkeypatch: pytest.MonkeyPatch, bright: int
) -> None:
    done = record()
    assert "no camera is calibrated yet" in done.output

    config, calibration = own.config(), own.calibration()
    assert config
    assert calibration
    place = own.CameraPlace(
        made=calibration.made, width=640, height=480, focal_px=(600, 600), centre_px=(320, 240),
        distortion=[], position_mm=(0, 0, 500), rotation=(1, 0, 0, 0), error_mm=1,
    )  # fmt: skip
    own.save(config.model_copy(update={"cameras": {"front": 2}}))
    own.save(calibration.model_copy(update={"cameras": {"front": place}}))
    closed, times = list[int](), iter(range(1000))

    class Webcam:
        def __init__(self, number: int, place: own.CameraPlace) -> None:
            self.number = number

        def picture(self, after: float = 0) -> tuple[Any, float]:
            return np.full((480, 640, 3), bright, np.uint8), next(times)

        def close(self) -> None:
            closed.append(self.number)

    monkeypatch.setattr(cameras, "Webcam", Webcam)
    monkeypatch.setattr(cameras, "found", dict)
    done = record()
    assert closed == [2]
    if bright < teaching.DARK:
        assert done.exit_code == 4
        assert "front camera's picture is too dark" in done.output
        assert not lerobot.log.exists()
        return
    assert done.exit_code == 0, done.output
    assert "cubes has 3 examples" in done.output
    said = lerobot.heard
    assert "robot.sim" not in said
    eye = json.loads(said["robot.cameras"])["front"]
    assert (eye["index_or_path"], eye["width"], eye["height"]) == (2, 640, 480)


def test_nothing_is_downloaded_without_a_yes(
    lerobot: LeRobot, monkeypatch: pytest.MonkeyPatch
) -> None:
    there: set[str] = set()
    monkeypatch.setattr(
        learned, "installed", lambda training=False: there >= {"base", *["more"][:training]}
    )
    monkeypatch.setattr(learned, "too_new", lambda: False)  # it is, on Linux with Python 3.14
    monkeypatch.setattr(learned, "install", lambda: there.add("base"))
    monkeypatch.setattr(learned, "install_training", lambda: there.add("more"))
    done = record("--sim")
    assert done.exit_code == 2
    assert f"{learned.size()} for LeRobot and PyTorch, and {learned.MORE}" in done.output
    assert not there
    assert record("--sim", "--yes").exit_code == 0
    assert there == {"base", "more"}


# --- Training ---


@pytest.fixture
def skill(lerobot: LeRobot, tmp_path: Path) -> Path:
    """With weights for an SO-101, and three examples in `cubes`."""
    folder = learned_skill(tmp_path / "skill", library.arm("so101"))
    (folder / "README.md").write_text("It works in 99 of 100 trials.")
    image = {"type": "VISUAL", "shape": [3, 240, 320]}
    config = {"input_features": {"observation.images.front": image}}
    (folder / "weights/config.json").write_text(json.dumps(config))
    assert record("--sim").exit_code == 0
    lerobot.log.unlink()
    return folder


def finetune(*more: str, arm: str = "so101") -> Result:
    return ropaca("finetune", "./skill", "--data", "cubes", "--arm", arm, *more)


def new(folder: Path) -> LearnedSkill:
    skill = library.skill(str(folder))[1]
    assert isinstance(skill, LearnedSkill)
    return skill


def test_a_skill_goes_on_learning(skill: Path, lerobot: LeRobot, tmp_path: Path) -> None:
    shown = finetune()
    assert shown.exit_code == 0, shown.output
    assert "Add --yes to run it here." in shown.output
    assert not lerobot.log.exists()

    done = finetune("--yes")
    assert done.exit_code == 0, done.output
    said = lerobot.heard
    assert said["policy.path"] == str(skill / "weights")
    assert said["policy.pretrained_backbone_weights"] == "null"
    for each in ("policy.push_to_hub", "save_checkpoint_to_hub", "trackio.enable"):
        assert said[each] == "false"
    assert all(f"--{name}={value}" in shown.output for name, value in said.items())

    made = tmp_path / "pick-red-cube-so101"
    trained = new(made)
    assert trained.name == "pick-red-cube-so101"
    assert trained.trained_on.model_dump() == {
        "arms": ["so101"], "episodes": 3, "simulated": True, "reference_images": {},
        "area": None, "remembers": False,
    }  # fmt: skip
    assert trained.success == new(skill).success
    assert not (made / "README.md").exists()  # what it says was measured with the old weights
    files = {file.name for file in (made / "weights").iterdir()}
    assert files == {"config.json", "model.safetensors", "policy_preprocessor.json"}
    assert "secret" not in (made / "weights/config.json").read_text()
    assert ropaca("check", "./pick-red-cube-so101", "--arm", "so101").exit_code == 0
    assert "already" in finetune("--yes").output


def test_a_training_goes_on_after_an_interruption(
    skill: Path, lerobot: LeRobot, tmp_path: Path
) -> None:
    lerobot.acts(divided=2, code=130)
    done = finetune("--yes")
    assert done.exit_code == 130
    assert "The same command goes on from its last checkpoint." in done.output
    assert not (tmp_path / "pick-red-cube-so101").exists()
    lerobot.log.unlink()

    lerobot.acts()
    assert ropaca("record", "x", "--out", "others", "--sim").exit_code == 0
    others = finetune("--yes", "--data", "others")
    assert others.exit_code == 2
    assert "is from a training with" in others.output

    assert finetune("--yes").exit_code == 0
    said = lerobot.heard
    assert said["resume"] == "true"
    assert Path(said["config_path"]).name == "train_config.json"
    assert new(tmp_path / "pick-red-cube-so101").trained_on.episodes == 3


def test_an_arm_with_other_joints_begins_from_nothing(
    skill: Path, lerobot: LeRobot, tmp_path: Path
) -> None:
    panda: Robot = library.arm("panda")
    lerobot.acts(names=[*(joint.name for joint in panda.profile.joints), "gripper"])
    assert ropaca("record", "x", "--out", "far", "--sim", "--arm", "panda").exit_code == 0
    done = finetune("--data", "far", "--yes", arm="panda")
    assert done.exit_code == 0, done.output
    assert "begins from nothing" in done.output
    assert "it was made for 5 joints, and this arm has 7" in done.output
    said = lerobot.heard
    assert "policy.path" not in said
    assert said["policy.type"] == "act"
    assert (said["policy.chunk_size"], said["policy.n_action_steps"]) == ("20", "10")
    trained = new(tmp_path / "pick-red-cube-panda")
    assert trained.trained_on.arms == ["panda"]
    assert trained.requires.min_joints == 7
    assert ropaca("check", "./pick-red-cube-panda", "--arm", "panda").exit_code == 0


@pytest.mark.parametrize(
    ("file", "old", "new", "why"),
    [
        ("skill.yaml", "rate_hz: 10", "rate_hz: 20", "it moves 20 times a second"),
        ("skill.yaml", "degrees", "radians", "its numbers mean something else"),
        ("skill.yaml", "./weights", "./nowhere", "it has no weights"),
        ("weights/config.json", "240", "480", "pictures of another size"),
        ("weights/config.json", "VISUAL", "[", "it saw through other cameras"),
    ],
)
def test_why_it_begins_from_nothing(skill: Path, file: str, old: str, new: str, why: str) -> None:
    text = (skill / file).read_text()
    assert old in text
    (skill / file).write_text(text.replace(old, new))
    done = finetune()
    assert why in done.output
    assert "--policy.type=act" in done.output
    assert "--steps=100000" in done.output


def test_the_cloud_is_only_explained(
    skill: Path, lerobot: LeRobot, monkeypatch: pytest.MonkeyPatch
) -> None:
    done = finetune("--cloud", "--yes")
    assert done.exit_code == 0, done.output
    for part in (
        "never rents anything", "costs money: $1.00 an hour", "uploads your examples", "private",
        "--job.target=a10g-small", "--job.timeout=10h", "--policy.type=act", "--steps=100000",
        "those are only on this computer", "--trackio.enable=false",
    ):  # fmt: skip
        assert part in done.output
    assert not lerobot.log.exists()

    # Weights that are on Hugging Face can be found there.
    file, commit = skill / "skill.yaml", "0123456789" * 4
    file.write_text(file.read_text().replace("./weights", f"someone/pick@{commit}"))
    monkeypatch.setattr(learned, "weights", lambda source, where: skill / "weights")
    output = finetune("--cloud").output
    assert "--policy.path=someone/pick " in output
    assert f"--policy.pretrained_revision={commit}" in output


def test_what_cannot_be_trained(skill: Path, lerobot: LeRobot, tmp_path: Path) -> None:
    wave = ropaca("finetune", "wave", "--data", "cubes")
    assert (wave.exit_code, "nothing to train" in wave.output) == (2, True)
    hand_skill(tmp_path / "hand", library.arm("so101"))
    hand = ropaca("finetune", "./hand", "--data", "cubes")
    assert (hand.exit_code, "knows no joints" in hand.output) == (3, True)
    koch = finetune(arm="koch")
    assert (koch.exit_code, "Add --arm so101." in koch.output) == (2, True)
    assert "There are no examples in" in finetune("--data", "nowhere").output
    assert "can't be like this. name" in finetune("--out", "My Skill").output
    info = tmp_path / "cubes/meta/info.json"
    text = info.read_text()
    info.write_text(text.replace("ropaca_so101", "so101_follower"))
    assert "other zero points" in finetune().output
    info.write_text(text.replace("v3.0", "v2.1"))
    assert "isn't what LeRobot 0.7 writes" in finetune().output
    manifest = yaml.safe_load((skill / "skill.yaml").read_text())
    (skill / "skill.yaml").write_text(
        yaml.safe_dump({**manifest, "finetune": {"supported": False}})
    )
    info.write_text(text)
    assert "can't be trained further" in finetune().output
    assert not lerobot.log.exists()
