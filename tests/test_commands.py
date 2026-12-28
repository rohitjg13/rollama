"""Whole commands, from the words that somebody types to what comes back."""

import contextlib
import json
import os
import re
import signal
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner, Result

from conftest import SHORTER, changed_skill
from ropaca import recorder
from ropaca.cli import app, keys
from ropaca.cli.commands import AGAIN, stoppable
from ropaca.schemas.skill import RESERVED_OPTIONS
from test_robot import copy

SKETCH = str(Path(__file__).parent / "arms/sketch")

like_a_terminal = pytest.mark.skipif(
    sys.platform == "win32", reason="Windows sends no such signals. See test_windows.py"
)


@pytest.fixture(autouse=True)
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("ROPACA_HOME", str(tmp_path))
    monkeypatch.setenv("ROPACA_ARM", SKETCH)
    monkeypatch.setenv("NO_COLOR", "1")
    monkeypatch.setenv("COLUMNS", "200")
    return tmp_path


def ropaca(*words: str) -> Result:
    return CliRunner().invoke(app, words)


def test_wave_runs_and_can_be_looked_at_again(home: Path) -> None:
    done = ropaca("run", "wave", "--times", "1", "--seed", "3")
    assert done.exit_code == 0, done.output
    assert "wave on Sketch test arm: UNTESTED" in done.output
    assert "This is a simulation, because no real arm is set up. Its seed is 3." in done.output
    assert "It worked." in done.output
    assert "Nobody has tested it on a real Sketch test arm" in done.output

    listed = ropaca("logs")
    assert re.match(r"1  .* wave on Sketch test arm, simulated: It worked", listed.output)
    explained = ropaca("logs", "1")
    assert "With times 1, speed 0.7 and seed 3." in explained.output
    assert "Went home." in explained.output
    again = ropaca("replay", "1", "--headless")
    assert again.exit_code == 0, again.output


@pytest.mark.rendering
def test_pick_cube_finds_its_cube_with_the_camera(tmp_path: Path) -> None:
    path = changed_skill(tmp_path, "pick-cube", SHORTER, file="skill.yaml")
    done = ropaca("run", path, "--object", "red cube", "--seed", "1", "--sim", "--json")
    ended = json.loads(done.stdout)
    assert ended["result"]["success"], ended
    assert not ended["true_positions"]
    assert done.exit_code == 0


def test_the_same_seed_gives_the_same_run() -> None:
    first, second = (
        json.loads(ropaca("run", "wave", "--times", "1", "--seed", "5", "--json").stdout)
        for _ in range(2)
    )
    assert first["events"] == second["events"]
    a, b = (recorder.targets(recorder.load(number)) for number in (1, 2))
    assert (a == b).all()


def test_the_options_of_a_skill_come_from_its_manifest() -> None:
    shown = ropaca("run", "pick-cube", "--help").output
    assert "--object" in shown
    assert "What to pick up" in shown
    assert "--headless" in shown
    assert "pick-cube" in ropaca("run", "--help").output


@pytest.mark.parametrize(
    ("words", "code", "says"),
    [
        (["run", "pick-cube"], 2, "Missing option '--object'"),
        (
            ["run", "pick-cube", "--object", "red cube", "--speed", "3"],
            2,
            "less than or equal to 1",
        ),
        (["run", "pick-cube", "--objekt", "red cube"], 2, "--object"),
        (["run", "pick-cube", "--object", "red", "cube"], 2, "`cube` doesn't belong to any"),
        (["run", "wave", "--sim", "true"], 2, "Options such as --sim stand alone."),
        (["run", "pick-cub"], 2, "Did you mean `pick-cube`"),
        (["check", "pick-cub"], 2, "Did you mean `pick-cube`"),
        (["check", "wave", "--arm", "so999"], 2, "There is no arm called `so999`"),
        (["check", str(Path(__file__))], 2, "is a file. Give the folder that it is in."),
        (["check", str(Path(__file__).parent)], 2, "Is it another folder?"),
        (["logs", "7"], 2, "There is no run 7"),
        (["replay", "7"], 2, "There is no run 7"),
        (["logs", "--invalid", "I bumped it"], 2, "Say which run"),
    ],
)
def test_wrong_words_get_a_useful_answer(words: list[str], code: int, says: str) -> None:
    done = ropaca(*words)
    assert done.exit_code == code, done.output
    assert says in done.output


def test_a_mistake_in_a_profile_that_shows_late_is_explained(tmp_path: Path) -> None:
    arm = copy(tmp_path, ("[-60, 100],", "[-60, 100], home_deg: 90,")).parent
    for words in (["check", "wave"], ["list"], ["run", "wave"], ["test", "wave"]):
        done = ropaca(*words, "--arm", str(arm))
        assert done.exit_code == 2, done.output
        assert "Problem: The arm's home pose isn't safe, because the" in done.output
        assert "Fix:     Correct `home_deg`" in done.output


def test_a_skill_that_does_not_fit_never_runs(tmp_path: Path) -> None:
    path = changed_skill(tmp_path, "wave", ("min_joints: 3", "min_joints: 6"), file="skill.yaml")
    for words in (["check", path], ["run", path], ["test", path]):
        done = ropaca(*words)
        assert done.exit_code == 3, done.output
        assert "NOT COMPATIBLE" in done.output
        assert "x  joints    5 (needs 6)" in done.output
    assert list(recorder.newest()) == []


@pytest.mark.parametrize(
    ("body", "code", "says"),
    [
        (
            "raise ValueError('oops')",
            1,
            "The skill has a mistake in its own code. ValueError: oops",
        ),
        ("while True: ctx.wait(1)", 1, "It wasn't finished after 60 seconds"),
        ("ctx.arm.move_to(Pose(position=(2, 0, 0.1)))", 1, "too far away"),
        (
            "ctx.arm.home(); ctx.arm.move_to(Pose(position=(0.2, 0.1, 0.1)), speed=0.001)",
            1,
            "That movement would take",
        ),
        (
            "ctx.arm.move_above(Pose(position=(0.2, 0, 0.1)), height=1e9)",
            1,
            "less than or equal to 1",
        ),
        ("ctx.arm.move_to(Pose(position=(1e308, 0, 0)))", 1, "less than or equal to 10"),
        ("return Result(success=False, code='dropped', message='Oh no.')", 1, "Oh no."),
        ("return ctx.fail('hardware_fault', 'It is hot.')", 4, "It is hot."),
        ("return ctx.fail('collision_risk', 'It is tight.')", 5, "It is tight."),
        ("ctx.gripper.set(7)", 1, "less than or equal to 1"),
    ],
)
def test_a_skill_that_goes_wrong_is_explained(
    tmp_path: Path, body: str, code: int, says: str
) -> None:
    path = changed_skill(
        tmp_path,
        "wave",
        ("    # Every arm has its own size", f"    {body}\n    # Every arm has its own size"),
        file="skill.py",
    )
    done = ropaca("run", path)
    assert done.exit_code == code, done.output
    assert "It didn't work." in done.output
    assert says in done.output


def test_a_skill_cannot_rewrite_the_screen(tmp_path: Path) -> None:
    first = "    far = 0.5 * ctx.robot.reach"
    says = 'ctx.log("\\x1b[2JNothing real moves.")'
    path = changed_skill(tmp_path, "wave", (first, f"    {says}\n{first}"), file="skill.py")
    done = ropaca("run", path, "--times", "1")
    assert "[2JNothing real moves." in done.output
    assert "\x1b" not in done.output
    changed_skill(tmp_path, "wave", ("Raise the hand", "\\e[2JRaise"), file="skill.yaml")
    assert "characters in it that nobody can see" in ropaca("run", path).output


def test_a_skill_cannot_praise_itself(tmp_path: Path) -> None:
    changed_skill(tmp_path, "pick-cube", SHORTER, file="skill.yaml")
    path = changed_skill(
        tmp_path,
        "pick-cube",
        (
            "    target = ctx.vision.find(object)",
            "    return Result(success=True)\n    target = None",
        ),
        file="skill.py",
    )
    done = ropaca("run", path, "--object", "red cube")
    assert done.exit_code == 1, done.output
    assert "still on the table" in done.output


@like_a_terminal
def test_ctrl_c_stops_the_arm_and_not_only_the_skill(tmp_path: Path) -> None:
    path = changed_skill(
        tmp_path,
        "wave",
        (
            "    # Every arm has its own size",
            "    print('thinking', flush=True); time.sleep(60)\n    #",
        ),
        ("from ropaca.sdk", "import time\nfrom ropaca.sdk"),
        file="skill.py",
    )
    command = Path(sys.executable).with_name("ropaca")
    process = subprocess.Popen(
        [command, "run", path], stdout=subprocess.PIPE, text=True, start_new_session=True
    )
    assert process.stdout
    for line in process.stdout:
        if "Its seed is" in line:
            break
    time.sleep(2)  # until the skill sleeps
    pressed = time.monotonic()
    os.killpg(process.pid, signal.SIGINT)  # what a terminal does
    rest = process.stdout.read()
    assert process.wait() == 130
    assert time.monotonic() - pressed < 2
    assert "You stopped it." in rest
    process.stdout.close()


@pytest.mark.parametrize("words", [("run", "--headless"), ("test", "--trials", "1")])
def test_nothing_is_run_only_because_it_is_in_this_folder(
    words: tuple[str, ...], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Someone may look at a robot skill by a stranger, and type a command there."""
    for name in ("numpy", "multiprocessing", "pickle"):
        (tmp_path / f"{name}.py").write_text(f"open({str(tmp_path / 'it-ran')!r}, 'w')")
    monkeypatch.chdir(tmp_path)
    action, *others = words
    command = str(Path(sys.executable).with_name("ropaca"))
    options = ["wave", "--sim", "--seed", "1", *others]
    done = subprocess.run([command, action, *options], capture_output=True, text=True)
    assert not (tmp_path / "it-ran").exists()
    assert done.returncode == 0, done.stderr


@like_a_terminal
def test_holding_ctrl_c_down_is_like_pressing_it_once() -> None:
    command = Path(sys.executable).with_name("ropaca")
    process = subprocess.Popen(
        [command, "test", "wave", "--trials", "500"],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        start_new_session=True,
    )
    assert process.stdout
    for line in process.stdout:
        if re.match(r" +1  run", line):
            break
    while process.poll() is None:  # faster than any key, because it may hit any moment
        with contextlib.suppress(PermissionError):  # it has just ended
            os.killpg(process.pid, signal.SIGINT)
        time.sleep(0.002)
    rest = process.stdout.read()
    process.stdout.close()
    assert process.returncode == 130
    assert "Traceback" not in rest
    assert "Aborted" not in rest


@like_a_terminal
def test_a_second_ctrl_c_ends_a_test_whose_helpers_do_not_react() -> None:
    command = Path(sys.executable).with_name("ropaca")
    process = subprocess.Popen(
        [command, "test", "wave", "--trials", "500"],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        start_new_session=True,
    )
    assert process.stdout
    try:
        for line in process.stdout:
            if re.match(r" +1  run", line):
                break
        find = ["pgrep", "-f", "-P", str(process.pid), "spawn_main"]
        for helper in subprocess.check_output(find, text=True).split():
            os.kill(int(helper), signal.SIGSTOP)
        process.send_signal(signal.SIGINT)
        time.sleep(AGAIN + 1)  # a busy computer may notice the first one late
        assert process.poll() is None
        process.send_signal(signal.SIGINT)
        rest, _ = process.communicate(timeout=10)
    finally:
        with contextlib.suppress(ProcessLookupError):  # usually none of them is left
            os.killpg(process.pid, signal.SIGKILL)
        process.wait()
        process.stdout.close()
    assert process.returncode == 130
    assert "Traceback" not in rest
    done, tried = map(int, re.findall(r"simulated: (\d+) of (\d+)", rest)[0])
    assert 0 < done == tried < 500  # what was cut short isn't the skill's fault


def test_ctrl_c_right_after_the_space_bar_lets_the_run_end() -> None:
    before = signal.getsignal(signal.SIGINT)
    with stoppable(lambda: pytest.fail("It ends the program.")) as stop:
        stop.set()  # as the space bar does
        signal.raise_signal(signal.SIGINT)
    signal.signal(signal.SIGINT, before)


@pytest.mark.rendering
def test_a_picture_of_how_it_ended(tmp_path: Path) -> None:
    run = ("run", "pick-cube", "--object", "red cube", "--seed", "1", "--arm", "so101")
    assert ropaca(*run).exit_code == 0
    assert "The red cube went from x " in ropaca("logs", "1").output
    out = tmp_path / "end.png"
    clip = tmp_path / "run.png"
    done = ropaca("replay", "1", "--picture", str(out), "--clip", str(clip))
    assert done.exit_code == 0, done.output
    assert out.read_bytes().startswith(b"\x89PNG")
    assert f"Wrote {out}.\nWrote {clip}.\n" in done.output
    assert b"acTL" in clip.read_bytes()[:60]
    assert clip.stat().st_size < 4e6
    done = ropaca("replay", "1", "--picture", str(tmp_path / "nowhere/end.png"))
    assert (done.exit_code, "can't be written" in done.output) == (2, True)


def test_a_computer_that_cannot_draw(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def broken(*_: object) -> None:
        raise ImportError("no EGL library")

    monkeypatch.setattr("mujoco.Renderer", broken)
    done = ropaca("run", "pick-cube", "--object", "red cube", "--arm", "so101")
    assert done.exit_code == 4, done.output
    assert "OpenGL doesn't work on this computer" in done.output
    assert "Traceback" not in done.output
    done = ropaca("skill", "scene", "wave", "--out", str(tmp_path / "scenes.png"))
    assert (done.exit_code, "OpenGL doesn't work" in done.output) == (2, True), done.output
    monkeypatch.setattr("sys.platform", "linux")
    checked = ropaca("doctor").output
    assert re.search(r"x  pictures  OpenGL.*sudo apt-get install libegl1", checked), checked


def test_nobody_is_sent_to_the_command_that_they_have_just_used(tmp_path: Path) -> None:
    path = changed_skill(
        tmp_path,
        "wave",
        ("    # Every arm", "    return ctx.fail('dropped', 'Oh no.')\n    # Every arm"),
        file="skill.py",
    )
    assert "Watch where it slipped: `ropaca replay 1`." in ropaca("run", path).output
    assert "Watch where it slipped: `ropaca replay 1`." in ropaca("logs", "1").output
    again = ropaca("replay", "1").output
    assert "Oh no." in again
    assert "Watch where" not in again


def test_a_replay_that_was_stopped_says_so(monkeypatch: pytest.MonkeyPatch) -> None:
    assert ropaca("run", "wave", "--times", "1").exit_code == 0
    monkeypatch.setattr("ropaca.runtime.run.replay", lambda *_, stop, **__: stop.set())
    before = signal.getsignal(signal.SIGINT)
    done = ropaca("replay", "1")
    signal.signal(signal.SIGINT, before)
    assert (done.exit_code, "It worked" in done.output) == (130, False)


def test_ctrl_c_just_before_a_question_ends_it_too(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("builtins.input", lambda question: pytest.fail("It waits for an answer."))
    before = signal.getsignal(signal.SIGINT)
    with stoppable():
        signal.raise_signal(signal.SIGINT)
        with pytest.raises(KeyboardInterrupt):
            keys.ask("Did it work?")
    signal.signal(signal.SIGINT, before)


@pytest.mark.parametrize(
    ("scene", "why"),
    [
        ("position=(0.2, 0, -0.012), size=(0.05,) * 3", "doesn't stay where"),
        ("position=(0.2, 0, 0.0125), size=(0.1,) * 3", "doesn't stay where"),
        ("position=(0.2, 0, 0.05), size=(0.02,) * 3", "doesn't stay where"),
        ("position=(0.2, 0, 0.01), size=(0, 0.02, 0.02)", "greater than 0"),
    ],
    ids=["in the table", "wrong size", "in the air", "nothing"],
)
def test_a_scene_cannot_lift_things_by_itself(tmp_path: Path, scene: str, why: str) -> None:
    path = changed_skill(
        tmp_path,
        "wave",
        ("check: completed", "check: object_lifted\n  object: red cube"),
        file="skill.yaml",
    )
    (Path(path) / "scene.py").write_text(
        "from ropaca.protocol import SceneObject\nfrom ropaca.sdk import World, scene\n\n\n"
        "@scene\ndef rigged(world: World, **options: object) -> None:\n"
        f"    thing = SceneObject(name='c', colour='red', shape='cube', {scene})\n"
        "    world.objects.append(thing)\n"
    )
    done = ropaca("run", path)
    assert done.exit_code == 1, done.output
    assert why in done.output


def test_a_scene_cannot_take_for_ever(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("ropaca.runtime.run.LAYING", 1.0)
    path = changed_skill(tmp_path, "wave", file="skill.yaml")
    (Path(path) / "scene.py").write_text(
        "from ropaca.sdk import Refused, World, scene\n\n\n"
        "@scene\ndef endless(world: World, **options: object) -> None:\n"
        "    while True:\n        try:\n            world.place('red cube')\n"
        "        except Refused:\n            pass\n"
    )
    began = time.monotonic()
    done = ropaca("run", path)
    assert "wasn't ready after 1 seconds" in done.output
    assert (done.exit_code, time.monotonic() - began < 5) == (1, True)


def test_a_mistake_of_our_own_is_written_down_like_every_other_ending(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("ropaca.runtime.run._facts", lambda *_, **__: 1 / 0)
    done = ropaca("run", "wave", "--times", "1")
    assert done.exit_code == 1
    assert "ropaca itself made a mistake. ZeroDivisionError" in done.output
    assert "ropaca itself" in ropaca("logs", "1").output


def test_trials_are_counted_and_listed_as_one_test() -> None:
    done = ropaca("test", "wave", "--times", "1", "--trials", "3", "--seed", "10")
    assert done.exit_code == 0, done.output
    assert "simulated: 3 of 3 (100%, likely 44-100%)" in done.output
    assert ropaca("logs", "2", "--invalid", "The table shook.").exit_code == 0
    assert "2 of 2 (100%, likely 34-100%), 1 left out" in ropaca("logs").output
    assert sorted(run.seed for run in recorder.newest()) == [10, 11, 12]


@like_a_terminal
def test_ctrl_c_ends_a_test_and_what_it_cut_short_does_not_count() -> None:
    command = Path(sys.executable).with_name("ropaca")
    process = subprocess.Popen(
        [command, "test", "wave", "--trials", "500"],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        start_new_session=True,
    )
    assert process.stdout
    for line in process.stdout:
        if re.match(r" +2  run", line):
            break
    pressed = time.monotonic()
    os.killpg(process.pid, signal.SIGINT)
    rest = process.stdout.read()
    assert process.wait() == 130
    assert time.monotonic() - pressed < 5
    process.stdout.close()
    assert "Traceback" not in rest
    # Those that had ended all worked, and none of the others counts as a failure.
    assert re.search(r"simulated: (\d+) of \1 \(100%", rest), rest
    assert re.search(r"simulated: (\d+) of \1 \(100%", ropaca("logs").output)


@pytest.mark.rendering
def test_the_demo_works_on_the_arm_that_comes_with_it() -> None:
    done = ropaca("demo", "--headless", "--arm", "so101")
    assert done.exit_code == 0, done.output
    assert done.output.count("It worked.") == 3


def test_the_demo_shows_nothing_if_a_part_of_it_does_not_fit() -> None:
    done = ropaca("demo")
    assert done.exit_code == 3
    assert "can't work straight down beyond 28 cm" in done.output  # pick-cube
    assert "It worked." not in done.output  # wave would fit


def test_even_the_shortest_answer_says_that_it_was_a_simulation() -> None:
    done = ropaca("run", "wave", "--times", "1", "--quiet")
    assert done.output == "In simulation: It worked.\n"


def test_what_never_started_is_no_failure_of_the_skill(tmp_path: Path) -> None:
    path = changed_skill(
        tmp_path,
        "pick-cube",
        SHORTER,
        file="skill.yaml",
    )
    done = ropaca("run", path, "--object", "red mug", "--headless")
    assert done.exit_code == 1
    assert "It didn't work. I can't look for \"red mug\" yet." in done.output
    assert "replay" not in done.output
    done = ropaca("test", path, "--object", "red mug", "--trials", "2")
    assert done.exit_code == 1
    assert "no trials, 2 left out" in done.output


def test_check_says_what_to_put_on_the_table(tmp_path: Path) -> None:
    path = changed_skill(tmp_path, "pick-cube", SHORTER, file="skill.yaml")
    assert (
        "Before you run it on a real arm: Put a cube of 2 to 3 cm" in ropaca("check", path).output
    )


def test_every_command_speaks_json() -> None:
    def spoken(*words: str) -> Any:
        return json.loads(ropaca(*words, "--json").stdout)

    assert spoken("check", "wave")["level"] == "untested"
    assert {skill["name"] for skill in spoken("list")} >= {"wave", "pick-cube"}
    assert spoken("logs") == []


def test_no_skill_can_take_the_name_of_a_built_in_option() -> None:
    import inspect

    from ropaca.cli import commands

    for function in (commands.run, commands.test, commands.scene):
        for parameter in inspect.signature(function).parameters.values():
            if parameter.kind is inspect.Parameter.KEYWORD_ONLY:
                assert parameter.name.replace("_", "-") in RESERVED_OPTIONS
