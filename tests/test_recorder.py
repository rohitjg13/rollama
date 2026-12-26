import errno
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from rollama import recorder
from rollama.protocol import Result, SceneObject
from rollama.recorder import Recording, Run, Unreadable
from rollama.types import JointTargets, RobotState

CUBE = SceneObject(
    name="red cube 1", colour="red", shape="cube", position=(0.2, 0, 0.0125), size=(0.025,) * 3
)


started: list[Recording] = []


@pytest.fixture(autouse=True)
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    monkeypatch.setenv("ROLLAMA_HOME", str(tmp_path))
    yield tmp_path
    while started:
        if motion := started.pop()._motion:
            motion.close()


def start(**changes: Any) -> Recording:
    about: dict[str, Any] = {
        "started": datetime.now(UTC),
        "rollama": "0.1.0",
        "skill": "pick-cube",
        "skill_version": "0.1.0",
        "skill_hash": "abc",
        "arm": "sketch",
        "arm_name": "Sketch",
        "arm_model": "sketch",
        "profile_version": "1.0.0",
        "simulated": True,
        "seed": 7,
        "speed": 1.0,
        "params": {"object": "red cube", "speed": 0.5, "times": 3, "loud": True},
    }
    started.append(Recording(Run(**about | changes), ["base", "elbow"]))
    return started[-1]


def move(recording: Recording, ticks: int = 3) -> list[JointTargets]:
    sent = [JointTargets(np.array([i / 3, -i / 7]), i / 11) for i in range(ticks)]
    for i, targets in enumerate(sent):
        recording.tick(RobotState(i * 0.02, targets.joints * 0.9, targets.gripper), targets)
    return sent


def finish(recording: Recording, success: bool = True) -> Run:
    return recording.finish(Result(success=success, message="Done."), 1.234, "", [CUBE])


def test_a_run_comes_back_as_it_was() -> None:
    recording = start()
    sent = move(recording)
    recording.say("Saw a red cube.")
    ended = finish(recording)
    assert recorder.load(ended.id) == ended
    assert ended.params == {"object": "red cube", "speed": 0.5, "times": 3, "loud": True}
    assert [(event.time, event.text) for event in ended.events] == [(0.04, "Saw a red cube.")]
    assert ended.objects == (CUBE,)
    # Bit for bit, or else a replay would drift away from what happened.
    targets = recorder.targets(ended)
    assert (targets == [[*each.joints, each.gripper] for each in sent]).all()


def test_the_movement_opens_in_any_spreadsheet(home: Path) -> None:
    recording = start()
    move(recording)
    head, *rows = (home / "runs/1/motion.csv").read_text().splitlines()
    assert head == "time,base,elbow,gripper,base target,elbow target,gripper target"
    assert len(rows) == 3
    assert {row.count(",") for row in rows} == {6}


def test_a_run_that_was_cut_off_can_still_be_read(home: Path) -> None:
    move(start())  # and then the power goes
    with (home / "runs/1/motion.csv").open("a") as motion:
        motion.write("0.06,0.1")
    cut_off = recorder.load(1)
    assert cut_off.result is None
    assert len(recorder.targets(cut_off)) == 3


def test_runs_are_numbered_and_listed_newest_first() -> None:
    assert [finish(start()).id for _ in range(3)] == [1, 2, 3]
    assert [run.id for run in recorder.newest()] == [3, 2, 1]


def test_a_full_disk_never_stops_the_arm() -> None:
    recording = start()

    class Full:
        def write(self, line: str) -> None:
            raise OSError(errno.ENOSPC, "No space left on device")

        def close(self) -> None:
            pass

    assert recording._motion
    recording._motion.close()
    recording._motion = Full()  # type: ignore[assignment]
    move(recording)
    ended = finish(recording)
    (event,) = ended.events
    assert event.text == "The rest of the movement wasn't recorded: No space left on device."


def test_a_trial_can_be_left_out_but_not_forgotten() -> None:
    number = finish(start()).id
    recorder.leave_out(number, "I bumped the table.")
    assert recorder.load(number).invalid == "I bumped the table."
    assert [run.id for run in recorder.newest()] == [number]


def test_only_the_oldest_movements_are_deleted_and_never_a_result(home: Path) -> None:
    for _ in range(3):
        recording = start()
        move(recording, ticks=50)
        finish(recording)
    size = (home / "runs/3/motion.csv").stat().st_size
    recorder.tidy(most=2 * size)
    kept = [number for number in (1, 2, 3) if (home / f"runs/{number}/motion.csv").exists()]
    assert kept == [2, 3]
    assert [run.id for run in recorder.newest()] == [3, 2, 1]
    with pytest.raises(Unreadable, match="deleted to save space"):
        recorder.targets(recorder.load(1))


def test_what_cannot_be_read_says_why(home: Path) -> None:
    with pytest.raises(Unreadable, match="There is no run 5"):
        recorder.load(5)
    finish(start())
    (home / "runs/1/run.json").write_text("{}")
    with pytest.raises(Unreadable, match="damaged"):
        recorder.load(1)
    assert list(recorder.newest()) == []
    start()
    with pytest.raises(Unreadable, match="never moved"):
        recorder.targets(recorder.load(2))
