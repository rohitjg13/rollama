"""Learned skills with policies that only pretend. PyTorch isn't needed for any of this."""

import contextlib
import math
import re
import shutil
import subprocess
import sys
import threading
import time
import webbrowser
from collections.abc import Callable
from pathlib import Path
from typing import Any

import numpy as np
import pytest
import typer
from typer.testing import CliRunner

import ropaca.sdk
from conftest import changed_skill
from policies import learned_skill, pretend
from ropaca import learned, library, matcher, own, protocol
from ropaca.adapter import Adapter
from ropaca.cli import app, fetching, keys, page, real, trials
from ropaca.matcher import Check, Level
from ropaca.perception import pictures
from ropaca.recorder import Run
from ropaca.robot import Robot
from ropaca.runtime import controller
from ropaca.runtime.run import Options, perform, planner_for, simulate
from ropaca.runtime.worker import Worker, WorkerFailed
from ropaca.schemas import LearnedSkill
from ropaca.types import TICK, JointTargets, Lens, RobotState, View, now
from servos import TORQUE, ServoArm, servos

pytestmark = pytest.mark.usefixtures("home")

HOLD = "return (tuple(state),)"


@pytest.fixture
def so101() -> Robot:
    return library.arm("so101")


@pytest.fixture
def folder(tmp_path: Path, so101: Robot) -> Path:
    return learned_skill(tmp_path / "skill", so101)


def changed(folder: Path, *changes: tuple[str, str]) -> LearnedSkill:
    file = folder / "skill.yaml"
    text = file.read_text()
    for old, new in changes:
        assert old in text
        text = text.replace(old, new)
    file.write_text(text)
    skill = library.skill(str(folder))[1]
    assert isinstance(skill, LearnedSkill)
    return skill


# --- The adapter ---


def test_a_policy_has_its_own_order_and_units(folder: Path, so101: Robot) -> None:
    order = "[gripper, wrist_roll, wrist_flex, elbow_flex, shoulder_lift, shoulder_pan]"
    names = "[shoulder_pan, shoulder_lift, elbow_flex, wrist_flex, wrist_roll, gripper]"
    skill = changed(folder, (f"action: {names}", f"action: {order}"))
    adapter = Adapter.of(skill, so101, 1)
    joints = np.radians([10, 20, 30, 40, 50])
    assert adapter.state(RobotState(0, joints, 0.25)) == pytest.approx([10, 20, 30, 40, 50, 25])
    way = list(adapter.way([(75, 51, 41, 31, 21, 11)], JointTargets(joints, 0.25)))
    assert len(way) == 5  # a tenth of a second
    assert np.degrees(way[-1].joints) == pytest.approx([11, 21, 31, 41, 51])
    assert np.degrees(way[0].joints) == pytest.approx([10.2, 20.2, 30.2, 40.2, 50.2])
    assert way[-1].gripper == pytest.approx(0.75)
    assert adapter.too_fast == 0

    radians = Adapter.of(changed(folder, ("degrees", "radians")), so101, 1)
    assert radians.state(RobotState(0, joints, 1)) == pytest.approx([*joints, 100])


def test_no_step_is_faster_than_the_arm_and_that_is_counted(folder: Path, so101: Robot) -> None:
    for speed in (1, 0.25):
        adapter = Adapter.of(changed(folder), so101, speed)
        start = JointTargets(so101.home, 0)
        way = list(adapter.way([(1e6, 0, 0, 0, 0, 1e6)] * 3, start))
        assert len(way) == 15 / speed  # slower, not fewer
        joints = np.array([start.joints, *(each.joints for each in way)])
        assert (abs(np.diff(joints, axis=0)) <= so101.max_speed * speed * TICK * 1.001).all()
        assert max(each.gripper for each in way) == 1
        assert adapter.too_fast == 3


def test_a_rate_that_does_not_fit_the_ticks_keeps_its_time(folder: Path, so101: Robot) -> None:
    adapter = Adapter.of(changed(folder, ("rate_hz: 10", "rate_hz: 30")), so101, 1)
    assert len(list(adapter.way([(0.0,) * 6] * 30, JointTargets(so101.home, 0)))) == 50


@pytest.mark.parametrize(
    ("actions", "why"),
    [([(0.0,) * 5], "gave 5 numbers, and this takes 6"), ([(math.nan,) * 6], "isn't a number")],
)
def test_numbers_that_cannot_be_meant_for_it(
    folder: Path, so101: Robot, actions: list[tuple[float, ...]], why: str
) -> None:
    with pytest.raises(ValueError, match=why):
        list(Adapter.of(changed(folder), so101, 1).way(actions, JointTargets(so101.home, 0)))


# --- Whole runs, in simulation ---


def attempt(folder: Path, said: list[str] | None = None) -> Run:
    path, skill = library.skill(str(folder))
    say = (said if said is not None else []).append
    return simulate("so101", library.arm("so101"), path, skill, {}, Options(seed=1), say=say)


@pytest.mark.rendering
def test_a_policy_runs_until_its_time_is_up(
    folder: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    body = """\
assert images["front"].shape == (480, 640, 3)
assert images["front"].std() > 5
assert len(state) == 6
return [(30 * math.sin(calls[0]), *state[1:5], 100)] * 5"""
    pretend(monkeypatch, tmp_path, body)
    said: list[str] = []
    run = attempt(folder, said)
    assert run.result is not None
    # It is still moving when the time is up. The arm comes to rest, and only then ropaca looks.
    assert (run.result.success, run.result.code) == (False, "grasp_missed"), run.result
    assert run.result.message == "The red cube is still on the table."
    assert 3 < run.seconds < 5
    assert said[:3] == [
        "Loading the model.",
        "It runs on the processor, and thinks for up to 0.01 seconds after every 1.00 seconds of "
        "movement.",
        "The simulation waits for it. A real arm would stand still meanwhile.",
    ]


@pytest.mark.rendering
@pytest.mark.parametrize(
    ("body", "why"),
    [
        ("return ((float('nan'),) * 6,)", "finite number"),
        ("return ((0.0,) * 5,)", "The model gave 5 numbers, and this takes 6."),
        ("return ((0.0,) * 6,) * 100_000", "at most 1000"),
        ("raise RuntimeError('out of memory')", "The model failed. RuntimeError: out of memory"),
    ],
)
def test_a_bad_answer_ends_the_run(
    folder: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, body: str, why: str
) -> None:
    pretend(monkeypatch, tmp_path, body)
    run = attempt(folder)
    assert run.result is not None
    assert run.result.success is False
    assert why in run.result.message
    assert not run.invalid  # it had its turn


@pytest.mark.rendering
def test_far_jumps_become_slow_movements_and_are_told(
    folder: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pretend(monkeypatch, tmp_path, "return ((80.0 * (-1) ** calls[0], *state[1:]),)")
    said: list[str] = []
    run = attempt(folder, said)
    assert run.result is not None
    assert run.result.code == "grasp_missed", run.result  # and no fault
    told = [re.search(r"faster movement than this arm may do, (\d+) times", each) for each in said]
    assert any(each and int(each[1]) > 20 for each in told)


@pytest.mark.rendering
def test_a_policy_that_thinks_for_ever_runs_out_of_patience(
    folder: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pretend(monkeypatch, tmp_path, "while True: pass")
    monkeypatch.setattr(Worker.do, "__defaults__", (3, lambda: None))
    run = attempt(folder)
    assert run.result is not None
    assert (run.result.success, run.result.code) == (False, "timeout")


def test_a_model_that_cannot_be_loaded_never_starts(
    folder: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pretend(monkeypatch, tmp_path, HOLD, "raise ValueError('It takes 7 joint numbers.')")
    run = attempt(folder)
    assert "The model can't be loaded. ValueError: It takes 7 joint numbers." in run.invalid


def test_what_a_policy_is_told(folder: Path) -> None:
    """No name of an arm, no limits and no names of joints."""
    assert set(protocol.RunPolicy.model_fields) == {"job"}
    assert set(protocol.Observation.model_fields) == {"state", "images"}
    needs = {"job", "folder", "images", "state", "action", "device"}
    assert set(protocol.LoadPolicy.model_fields) == needs


def test_a_coded_skill_cannot_say_what_single_joints_do(tmp_path: Path) -> None:
    assert not hasattr(ropaca.sdk, "Act")
    sly = (
        "from ropaca import protocol\n    ctx.arm._ask(protocol.Act(actions=((0.0,) * 6,)))\n    "
        "# Every arm has its own size"
    )
    path = changed_skill(tmp_path, "wave", ("# Every arm has its own size", sly), file="skill.py")
    folder, skill = library.skill(path)
    run = simulate(
        "so101", library.arm("so101"), folder, skill, {"times": 1, "speed": 1}, Options()
    )
    assert run.result is not None
    assert run.result.message == "Only a learned skill can say what each joint does."


# --- A real arm, which is only played here ---


class Grey:
    def take(self) -> View:
        picture = np.full((480, 640, 3), 128, np.uint8)
        return View(picture, now(), Lens(640, 480, 600, 600, 320, 240), np.zeros(3), np.eye(3))


def on_a_real_arm(
    folder: Path, stop: threading.Event, say: Callable[[str], None], speed: float = 1
) -> Run:
    config = own.config()
    assert config
    mine = real.mine(library.arm("so101"), config)
    path, skill = library.skill(str(folder))
    return perform(
        "so101", mine.robot, path, skill, {}, Options(speed=speed), mine.backend, {"front": Grey()},
        say=say, stop=stop,
    )  # fmt: skip


@pytest.mark.keeps_time
def test_a_real_arm_holds_while_the_policy_thinks(
    folder: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, arm: ServoArm
) -> None:
    monkeypatch.setattr(controller, "LATEST", 2)  # this computer may be busy
    pretend(
        monkeypatch, tmp_path, "time.sleep(0.4); return ((20 * (-1) ** calls[0], *state[1:]),) * 3"
    )
    said: list[str] = []
    run = on_a_real_arm(folder, threading.Event(), said.append)
    assert run.result is not None
    assert (run.result.success, run.result.message) == (False, "The gripper is empty."), said
    assert 3 < run.seconds < 6


def test_the_motors_stay_off_if_the_model_cannot_be_loaded(
    folder: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, arm: ServoArm
) -> None:
    pretend(monkeypatch, tmp_path, HOLD, "raise ValueError('Broken.')")
    assert "Broken." in on_a_real_arm(folder, threading.Event(), lambda text: None).invalid
    assert not any(servo[TORQUE, 1] for servo in servos(arm))


def test_a_model_that_is_too_slow_never_moves_a_real_arm(
    folder: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, arm: ServoArm
) -> None:
    pretend(monkeypatch, tmp_path, HOLD, thinks=1.5)  # and then the arm would move for a second
    run = on_a_real_arm(folder, threading.Event(), lambda text: None)
    assert "That is too slow, because the arm would stand still for longer" in run.invalid

    # The first run is slower, so the same delay is a smaller part of it.
    said, stop = list[str](), threading.Event()

    def say(text: str) -> None:
        said.append(text)
        if "That is slow." in text:
            stop.set()

    run = on_a_real_arm(folder, stop, say, speed=0.25)
    assert "up to 1.50 seconds after every 4.00 seconds of movement" in said[1]
    assert run.result is not None
    assert run.result.code == "stopped_by_user", said
    assert not any(servo[TORQUE, 1] for servo in servos(arm))


@pytest.mark.rendering
def test_a_simulation_waits_and_says_so(
    folder: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    asks = 'assert job.device == "cpu", job.device'
    pretend(monkeypatch, tmp_path, HOLD, asks, thinks=1.5)
    monkeypatch.setattr(learned, "installed", lambda: True)
    words = [str(folder), "--arm", "so101", "--sim"]
    ran = CliRunner().invoke(app, ["run", *words, "--device", "cpu"])
    assert "ropaca would refuse a real arm that." in ran.output
    assert "still on the table" in ran.output
    assert "says nothing about that delay" in ran.output
    # The helpers of a test have LeRobot's own environment, which isn't here.
    tested = CliRunner().invoke(app, ["test", *words, "--trials", "1", "--device", "cpu"])
    assert "says nothing about that delay" in tested.output


def test_only_a_model_has_a_device(folder: Path) -> None:
    assert "--device" in CliRunner().invoke(app, ["test", str(folder), "--help"]).output
    refused = CliRunner().invoke(app, ["run", "wave", "--sim", "--device", "cpu"])
    assert refused.exit_code == 2
    assert "No such option" in refused.output


def test_a_stop_works_while_the_model_loads(
    folder: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, arm: ServoArm
) -> None:
    pretend(monkeypatch, tmp_path, HOLD, "time.sleep(60)")
    stop = threading.Event()
    threading.Timer(2, stop.set).start()
    began = time.monotonic()
    run = on_a_real_arm(folder, stop, lambda text: None)
    assert run.result is not None
    assert run.result.code == "stopped_by_user"
    assert time.monotonic() - began < 10
    assert not any(servo[TORQUE, 1] for servo in servos(arm))


def test_people_see_how_it_was_in_training(
    folder: Path, monkeypatch: pytest.MonkeyPatch, arm: ServoArm
) -> None:
    simulated = "simulated: true}"
    skill = changed(folder, (simulated, "simulated: true, reference_images: {front: front.png}}"))
    config, happened, shown = own.config(), list[str](), list[Any]()
    assert config
    mine, eyes = real.mine(library.arm("so101"), config), {"front": Grey()}

    def ask(question: str) -> str:
        happened.append(question)
        until = now() + 10
        while "both look the same" in question and not shown and now() < until:
            time.sleep(0.01)
        return "go"

    def still_there(eyes: object, mine: real.Mine, say: object) -> real.Mine:
        happened.append("looks whether the camera was moved")
        return mine

    monkeypatch.setattr(real, "looking", lambda *given: contextlib.nullcontext(eyes))
    monkeypatch.setattr(real, "still_there", still_there)
    monkeypatch.setattr(real, "perform", lambda *given, **options: happened.append("moves"))
    monkeypatch.setattr(real, "need_a_person", lambda: None)
    monkeypatch.setattr(keys, "ask", ask)
    monkeypatch.setattr(webbrowser, "open", lambda address: None)
    monkeypatch.setattr(page.Page, "show", lambda self, image: shown.append(image))

    def begin() -> None:
        real.run(
            "so101", mine, folder, skill, {}, config, Level.UNTESTED, happened.append,
            threading.Event(),
        )  # fmt: skip

    with pytest.raises(typer.Exit):
        begin()
    assert not happened  # the picture isn't there

    red = np.zeros((240, 320, 3), np.uint8)
    red[..., 0] = 200
    (folder / "front.png").write_bytes(pictures.png(red))
    begin()
    assert "what the front camera sees now, mixed half and half" in happened[0]
    assert "both look the same" in happened[2]
    assert happened[3] == "looks whether the camera was moved"  # which may have been just now
    assert "Speed" in happened[4]
    assert happened[-3:] == ['Type "go" and press Enter to begin:', "", "moves"]
    assert shown[0].shape == (480, 640, 3)
    assert (shown[0] == (164, 64, 64)).all()

    happened.clear()
    trials.test(
        "so101", mine, folder, skill, {}, config, Level.UNTESTED, 0, 1, happened.append,
        threading.Event(),
    )  # fmt: skip
    assert "both look the same" in happened[2]

    # Without such a picture, "go" is the only question.
    happened.clear()
    skill = changed(folder, (", reference_images: {front: front.png}", ""))
    begin()
    assert "Speed" in happened[1]


# --- Which arms it may run on ---


def model_check(robot: Robot, skill: LearnedSkill) -> Check:
    found = {check.name: check for check in matcher.compare(skill, planner_for(robot, skill))}
    return found["model"]


def test_the_arm_it_was_trained_on(folder: Path, so101: Robot) -> None:
    check = model_check(so101, changed(folder))
    assert check == Check("model", True, "learned on this kind of arm, from 1 simulated example")


@pytest.mark.parametrize(
    ("old", "new", "why"),
    [
        ("arms: [so101]", "arms: [koch, panda]", "learned on koch, panda only"),
        ("state: [shoulder_pan, ", "state: [", "is for the joints shoulder_lift"),
        ("action: [shoulder_pan, ", "action: [gripper, ", "and this arm has shoulder_pan"),
        ("mode: absolute", "mode: delta", "delta actions, and that can't run yet"),
        ("degrees", "percent", "joints in percent, and that can't run yet"),
        ("policy: act", "policy: diffusion", "a diffusion policy, and that can't run yet"),
        (
            "space: joint",
            "space: ee, frame: base, rotation: rotvec",
            "places of the hand as `base` and `rotvec`, and that can't run yet",
        ),
    ],
)
def test_what_is_refused(folder: Path, so101: Robot, old: str, new: str, why: str) -> None:
    check = model_check(so101, changed(folder, (old, new)))
    assert not check.ok
    assert why in check.text


def test_every_other_arm_is_refused_before_anything_is_downloaded(folder: Path) -> None:
    for name in set(library.arms()) - {"so101"}:
        done = CliRunner().invoke(app, ["run", str(folder), "--arm", name, "--sim", "--yes"])
        assert done.exit_code == 3, done.output
        assert "learned on so101 only. Its numbers are the joint angles of that arm" in done.output


# --- What it needs, and what people are told ---


def test_nothing_is_downloaded_without_a_yes(
    folder: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    if sys.platform == "win32":
        pytest.skip("ropaca runs no neural network on Windows, see test_windows.py")
    commit = "0123456789" * 4
    changed(folder, ("./weights", f"someone/pick@{commit}"))
    done: list[Any] = []

    def install() -> None:
        done.append("LeRobot")
        pretend(monkeypatch, tmp_path, HOLD)
        monkeypatch.setattr(learned, "installed", lambda: True)

    monkeypatch.setattr(learned, "install", install)
    monkeypatch.setattr(learned, "weights_size", lambda where: 207_000_000)
    monkeypatch.setattr(learned, "fetch", done.append)
    words = ["run", str(folder), "--arm", "so101", "--sim"]
    asked = CliRunner().invoke(app, words)
    assert asked.exit_code == 2
    assert f"a download of about {learned.size()}" in asked.output
    assert "Add --yes to agree to that." in asked.output
    assert done == []
    agreed = CliRunner().invoke(app, [*words, "--yes"])
    assert "comes from someone/pick on Hugging Face. That is a download of 207 MB." in agreed.output
    assert done == ["LeRobot", f"someone/pick@{commit}"]
    # A coded skill never needs any of it.
    assert CliRunner().invoke(app, ["run", "wave", "--arm", "so101", "--sim"]).exit_code == 0
    assert len(done) == 2


def test_half_an_installation_is_none(home: Path) -> None:
    (home / "learned/bin").mkdir(parents=True)
    (home / "learned/bin/python").touch()
    with pytest.raises(WorkerFailed, match="isn't installed yet"):
        learned.python()
    receipt = home / "learned/installed.txt"
    receipt.write_text(Path(learned.__file__).with_name("learned.txt").read_text() + "\n")
    assert not learned.installed()  # another version of ropaca made it


def test_half_a_model_is_none(folder: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    where = f"someone/pick@{'0123456789' * 4}"

    def hub(command: list[str], **options: Any) -> Any:
        repository, commit, to, only_look = command[-4:]
        assert (repository, commit) == ("someone/pick", "0123456789" * 4)
        Path(to).mkdir(parents=True, exist_ok=True)  # as Hugging Face's own code does, always
        if only_look == "no":
            (Path(to) / "config.json").touch()
        return subprocess.CompletedProcess(command, 0, stdout="7\n")

    monkeypatch.setattr(learned, "python", lambda: sys.executable)
    monkeypatch.setattr(subprocess, "run", hub)
    assert learned.weights_size(where) == 7
    with pytest.raises(WorkerFailed, match="isn't downloaded yet"):
        learned.weights(folder, where)
    learned.fetch(where)
    assert (learned.weights(folder, where) / "config.json").is_file()
    with pytest.raises(WorkerFailed, match=r"no folder \./elsewhere in the skill"):
        learned.weights(folder, "./elsewhere")


def test_a_model_that_saw_no_real_picture_is_no_secret(folder: Path, so101: Robot) -> None:
    says = "only ever seen simulated pictures. Expect it to fail on a real arm. Untested on"
    assert says in real.known(changed(folder), folder, so101)
    assert "Nobody has tested it on a real SO-101." in real.known(changed(folder), folder, so101)
    done = CliRunner().invoke(app, ["check", str(folder), "--arm", "so101"])
    assert says in done.output
    seen = changed(folder, ("simulated: true", "simulated: false"))
    assert "simulated" not in real.known(seen, folder, so101)


def test_lerobot_starts_with_a_new_python(home: Path) -> None:
    """Python 3.14 refuses types that LeRobot gives it, and older ones refuse this one too."""
    packages = home / "learned/lib/python3.14/site-packages"
    packages.mkdir(parents=True)
    learned.program("lerobot-train")
    assert (packages / "ropaca_mended.pth").read_text() == "import ropaca_mended\n"
    use = "import argparse; argparse.ArgumentParser().add_argument('--x', type=int | None)"
    for first, works in (("", False), ("import ropaca_mended; ", True)):
        done = subprocess.run([sys.executable, "-c", first + use], cwd=packages, check=False)
        assert (done.returncode == 0) is works


@pytest.mark.parametrize(
    ("system", "made_with", "ours", "says"),
    [
        ("linux", "3.14", (3, 14), "uv tool install --python 3.13"),
        ("linux", "3.14", (3, 13), "400 MB for LeRobot"),  # an older ropaca was there: once more
        ("linux", "3.13", (3, 14), "about 120 MB"),
        ("darwin", "3.14", (3, 14), "about 120 MB"),
    ],
)
def test_recording_with_a_new_python_on_linux(
    home: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
    system: str, made_with: str, ours: tuple[int, int], says: str,
) -> None:  # fmt: skip
    (home / f"learned/lib/python{made_with}").mkdir(parents=True)
    shutil.copy(learned._wanted(), learned._receipt())
    monkeypatch.setattr(learned, "MORE", "120 MB")
    monkeypatch.setattr(learned, "size", lambda: "400 MB")
    monkeypatch.setattr(sys, "platform", system)
    monkeypatch.setattr(sys, "version_info", ours)
    with pytest.raises(typer.Exit):  # nobody has agreed to anything
        fetching.for_training(yes=False)
    assert says in " ".join(capsys.readouterr().err.split())
