"""The skill's process, and everything that can go wrong in it."""

import os
import re
import subprocess
import sys
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import numpy as np
import pytest

import ropaca.sdk
from ropaca import protocol
from ropaca.protocol import Grasp, Pose, Refused, Result, Target
from ropaca.runtime.worker import Worker, WorkerFailed

ROBOT = protocol.RobotFacts(
    name="Test arm",
    joints=5,
    reach=0.4,
    max_opening=0.06,
    payload=0.1,
    cameras=("front",),
    simulated=True,
)
CUBE = Target(colour="red", shape="cube", position=(0.2, 0, 0.0125), size=(0.025,) * 3)

type Run = Callable[..., Any]


class FakeRuntime:
    """Answers like an arm that can do anything within 30 cm."""

    def __init__(self) -> None:
        self.asked: list[str] = []
        self.worker: Worker | None = None

    def __call__(self, request: protocol.Request[Any]) -> Any:
        self.asked.append(request.ask)  # type: ignore[attr-defined]
        match request:
            case protocol.Find():
                return [CUBE] if request.description == "red cube" else []
            case protocol.PlanGrasp():
                down = (0.0, 1.0, 0.0, 0.0)
                return Grasp(
                    pose=Pose(position=request.target.position, rotation=down), width=0.025
                )
            case protocol.CanReach():
                return request.pose.position[0] < 0.3
            case protocol.Move() if request.pose.position[0] >= 0.3:
                raise Refused("out_of_reach", "That is too far away.")
            case protocol.WhereIsTool():
                return Pose(position=(0.2, 0, 0.1))
            case protocol.IsHolding():
                return None
            case protocol.CheckSuccess():
                return Result(success=True)
            case protocol.FindSpot():
                return protocol.Spot(x=0.2, y=0.1, turn=0.3)
            case protocol.TakeImage():
                assert self.worker is not None
                return self.worker.share(np.arange(4 * 6 * 3, dtype=np.uint8).reshape(4, 6, 3))
        return None


@pytest.fixture
def runtime() -> FakeRuntime:
    return FakeRuntime()


@pytest.fixture
def run(tmp_path: Path, runtime: FakeRuntime) -> Iterator[Run]:
    """Run the body of a skill in a real worker process."""
    workers = []

    def run(body: str, **options: Any) -> Any:
        lines = "\n    ".join(body.splitlines())
        (tmp_path / "skill.py").write_text(
            "import os, sys, time\nfrom ropaca.sdk import *\n"
            f"@skill\ndef go(ctx, **options):\n    {lines}\n"
        )
        worker = Worker(tmp_path)
        workers.append(worker)
        runtime.worker = worker
        worker.hello()
        job = protocol.RunSkill(params=options.pop("params", {}), robot=ROBOT)
        return worker.do(job, runtime, **options)

    yield run
    for worker in workers:
        worker.close()


def test_the_example_skill_runs(run: Run, runtime: FakeRuntime) -> None:
    ending = run("""\
target = ctx.vision.find(options["object"])
if target is None:
    return ctx.fail("object_not_found", "I can't see it.")
grasp = ctx.grasp.top_down(target)
if not ctx.arm.can_reach(grasp):
    return ctx.fail("out_of_reach", "Too far away.")
ctx.gripper.open()
ctx.arm.move_above(grasp, speed=0.5)
ctx.arm.move_to(grasp, speed=0.25)
ctx.gripper.close()
ctx.arm.lift(0.06, speed=0.5)
return ctx.check_success()""", params={"object": "red cube"})  # fmt: skip
    assert ending.result == Result(success=True)
    assert runtime.asked == [
        "vision.find",
        "grasp.top_down",
        "arm.can_reach",
        "gripper.set",
        "arm.move",
        "arm.move",
        "gripper.set",
        "arm.pose",
        "arm.move",
        "check_success",
    ]


def test_an_image_arrives_unchanged(run: Run) -> None:
    ending = run("return Result(success=None, message=str(ctx.vision.image().tolist()))")
    expected = np.arange(4 * 6 * 3).reshape(4, 6, 3).tolist()
    assert ending.result.message == str(expected)


def test_unknown_stays_unknown(run: Run) -> None:
    ending = run("return Result(success=ctx.gripper.is_holding())")
    assert ending.result.success is None


def test_a_refusal_the_skill_ignores_becomes_the_result(run: Run) -> None:
    ending = run("ctx.arm.move_to(Pose(position=(0.5, 0, 0.1)))")
    assert ending.result == Result(
        success=False, code="out_of_reach", message="That is too far away."
    )


def test_a_skill_can_handle_a_refusal(run: Run) -> None:
    ending = run("""\
try:
    ctx.arm.move_to(Pose(position=(0.5, 0, 0.1)))
except Refused as refused:
    return Result(success=True, message=refused.code)""")
    assert ending.result.message == "out_of_reach"


def test_printing_does_not_disturb_the_messages(run: Run) -> None:
    ending = run(
        'print("{} \\u5f20"); os.system("echo hello"); ctx.log("x"); return Result(success=True)'
    )
    assert ending.result.success is True


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        ("1 / 0", "ZeroDivisionError"),
        ("sys.exit(3)", "SystemExit"),
        ("ctx.arm.move_to(Pose(position=(0.2, 0, 0.1)), speed=7)", "less than or equal to 1"),
        ("ctx.arm.move_to(Pose(position=(float('nan'), 0, 0)))", "finite number"),
        ("Pose(position=(0.2, 0, 0.1), rotation=(0, 0, 0, 0))", "can't all be 0"),
    ],
)
def test_a_mistake_in_the_skill_is_reported(run: Run, body: str, expected: str) -> None:
    ending = run(body)
    assert isinstance(ending, protocol.Crashed)
    assert expected in ending.error
    first, where = ending.trace.splitlines()[:2]
    assert first.startswith("Traceback")
    assert "skill.py" in where  # and not our own code


def test_a_skill_must_return_a_result(run: Run) -> None:
    ending = run("return 5")
    assert isinstance(ending, protocol.Crashed)
    assert "returned int, not a Result" in ending.error


def test_a_skill_that_dies_is_noticed_at_once(run: Run) -> None:
    started = time.monotonic()
    with pytest.raises(WorkerFailed, match="exit code 7"):
        run("os._exit(7)")
    assert time.monotonic() - started < 10


@pytest.mark.skipif(sys.platform == "win32", reason="not true there: only the skill itself ends")
def test_nothing_that_a_skill_started_is_left_behind(run: Run, runtime: FakeRuntime) -> None:
    ending = run(
        "import subprocess\nchild = subprocess.Popen(['sleep', '60'])\n"
        "return Result(success=False, message=str(child.pid))"
    )
    child = int(ending.result.message)
    os.kill(child, 0)
    assert runtime.worker
    runtime.worker.close()
    for _ in range(50):
        try:
            os.kill(child, 0)
        except ProcessLookupError:
            return
        time.sleep(0.1)
    pytest.fail("It is still running.")


def test_a_skill_that_never_listens_ends_with_ropaca(tmp_path: Path) -> None:
    beat = tmp_path / "beat"
    (tmp_path / "skill.py").write_text(
        "import time\nfrom ropaca.sdk import *\n@skill\ndef go(ctx):\n    while True:\n"
        f"        time.sleep(0.01)\n        with open({str(beat)!r}, 'a') as f: f.write('.')\n"
    )
    code = (
        "import sys\nfrom pathlib import Path\nfrom ropaca import protocol\n"
        "from ropaca.runtime.worker import Worker\nfrom test_worker import ROBOT\n"
        "worker = Worker(Path(sys.argv[1]))\nworker.hello()\n"
        "worker.do(protocol.RunSkill(params={}, robot=ROBOT), lambda request: None)\n"
    )
    command = [sys.executable, "-c", code, str(tmp_path)]
    with subprocess.Popen(command, cwd=Path(__file__).parent) as program:
        while not beat.exists():
            assert program.poll() is None
            time.sleep(0.1)
        program.kill()
    size = -1
    for _ in range(20):
        if size == (size := beat.stat().st_size):
            return
        time.sleep(0.5)
    pytest.fail("It is still running.")


def test_a_process_that_ends_just_too_late_is_no_problem(
    run: Run, runtime: FakeRuntime, monkeypatch: pytest.MonkeyPatch
) -> None:
    run("return Result(success=False)")
    assert runtime.worker
    process = runtime.worker._process
    wait = process.wait

    def slow(timeout: float | None = None) -> int:
        if timeout is None:
            return wait()
        time.sleep(1)  # it has ended by now, but nobody has noticed
        raise subprocess.TimeoutExpired("worker", timeout)

    monkeypatch.setattr(process, "wait", slow)
    runtime.worker.close()


def test_a_frozen_skill_runs_out_of_patience(run: Run) -> None:
    said = r"did nothing for 0\.5 seconds\."
    if sys.platform != "win32":  # nobody can ask it there
        said += r" It was at line 6 of skill\.py\."
    with pytest.raises(Refused, match=said) as caught:
        run("x = 1\nwhile True: pass", patience=0.5)
    assert caught.value.code == "timeout"


@pytest.mark.keeps_time
def test_stop_works_while_the_skill_is_thinking(run: Run) -> None:
    asked: list[float] = []

    def stop() -> None:
        asked.append(time.monotonic())
        if len(asked) > 30:
            raise Refused("stopped_by_user", "You stopped it.")

    with pytest.raises(Refused) as caught:
        run("time.sleep(60)", check=stop)
    assert caught.value.code == "stopped_by_user"
    # The median, because a busy computer can be late once.
    assert np.median(np.diff(asked)) < 0.05


def test_a_skill_cannot_swallow_a_stop(
    run: Run, runtime: FakeRuntime, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse(self: FakeRuntime, request: protocol.Request[Any]) -> None:
        raise Refused("stopped_by_user", "Stopped.")

    monkeypatch.setattr(FakeRuntime, "__call__", refuse)
    with pytest.raises(WorkerFailed, match="exit code 0"):
        run("""\
while True:
    try:
        ctx.gripper.open()
    except Exception:
        pass""")


@pytest.mark.parametrize(
    "junk",
    ["not json", "[1]", '{"ask": "motor.set", "id": 3}', '{"done": "run"}', "x" * 2_000_000],
    ids=["text", "list", "unknown request", "bad ending", "huge"],
)
def test_nonsense_from_the_worker_is_refused(run: Run, junk: str) -> None:
    write = f"""\
for fd in range(3, 20):
    try:
        os.write(fd, {junk!r}.encode() + b"\\n")
    except OSError:
        pass
time.sleep(5)"""
    with pytest.raises(WorkerFailed, match="sent something"):
        run(write)


RAW = "raw = ctx.arm._ask.__self__\n"


@pytest.mark.parametrize(
    ("body", "why"),
    [
        pytest.param(
            "os.close(raw._outbox.fileno()); time.sleep(60)",
            "stopped talking",
            marks=pytest.mark.skipif(
                sys.platform == "win32",
                reason="what starts Python there keeps the pipe open, so only the patience ends it",
            ),
        ),
        ("os.write(raw._outbox.fileno(), b'[' * 200_000 + b'\\n'); time.sleep(60)", "isn't JSON"),
        (
            "from ropaca import protocol\n"
            "protocol.send(raw._outbox, protocol.SceneBuilt(objects=()))\ntime.sleep(60)",
            "something else than its job",
        ),
    ],
    ids=["silent", "deep", "wrong job"],
)
def test_a_skill_that_breaks_the_rules_is_noticed_at_once(run: Run, body: str, why: str) -> None:
    began = time.monotonic()
    with pytest.raises(WorkerFailed, match=why):
        run(RAW + body)
    assert time.monotonic() - began < 10


def test_a_skill_that_never_listens_cannot_hold_up_a_stop(run: Run) -> None:
    pressed = time.monotonic() + 1.5

    def stop() -> None:
        if time.monotonic() > pressed:
            raise Refused("stopped_by_user", "You stopped it.")

    with pytest.raises(Refused, match="You stopped it"):
        run(
            RAW + "from ropaca import protocol\n"
            "while True: protocol.send(raw._outbox, protocol.Find(description='red cube'))",
            check=stop,
        )
    assert time.monotonic() - pressed < 1  # and not the 30 seconds that a skill may think


def test_a_skill_that_never_stops_talking_has_to_wait(
    run: Run, monkeypatch: pytest.MonkeyPatch
) -> None:
    waiting = []

    def take_a_second(self: FakeRuntime, request: protocol.Request[Any]) -> None:
        time.sleep(1)
        assert self.worker
        waiting.append(self.worker._messages.qsize())

    monkeypatch.setattr(FakeRuntime, "__call__", take_a_second)
    with pytest.raises(WorkerFailed, match="sent something"):
        run(
            RAW + 'raw._outbox.write(b\'{"ask":"wait","seconds":1}\\n\')\n'
            "while True: raw._outbox.write(b'{}\\n' * 1000)",
        )
    assert waiting == [2]


def test_a_skill_cannot_break_a_picture_while_it_is_written(run: Run) -> None:
    """In a memory map, that would end the whole program, and nobody would stop the arm."""
    ending = run(
        RAW + "import threading\npath = str(raw._images)\n"
        "def cut():\n    while True: os.truncate(path, 0)\n"
        "threading.Thread(target=cut, daemon=True).start()\n"
        "from ropaca import protocol\n"
        "for _ in range(300):\n"
        "    protocol.send(raw._outbox, protocol.TakeImage(camera='front'))\n"
        "    protocol.receive(raw._inbox)\n"
        "return Result(success=True)"
    )
    assert ending.result.success


def test_a_scene_comes_back_as_data(tmp_path: Path, runtime: FakeRuntime) -> None:
    (tmp_path / "scene.py").write_text(
        "from ropaca.sdk import scene\n"
        "@scene\ndef table(world, object):\n"
        "    world.place(object)\n    world.place('blue block')\n"
    )
    with Worker(tmp_path) as worker:
        worker.hello()
        ending = worker.do(
            protocol.BuildScene(file="scene.py", seed=1, params={"object": "red cube"}), runtime
        )
    assert isinstance(ending, protocol.SceneBuilt)
    cube, block = ending.objects
    assert (cube.name, cube.position) == ("red cube 1", (0.2, 0.1, 0.0125))
    assert block.size == (0.05, 0.025, 0.025)


def test_every_request_says_what_its_answer_is() -> None:
    names = {request.__name__ for request in protocol.ALL_REQUESTS}
    assert len(names) == 19
    for request in protocol.ALL_REQUESTS:
        protocol.answer_type(request.model_construct())


def test_the_core_rule() -> None:
    """A skill never mentions pins, motors or boards, so it isn't given any words for them."""
    words = re.compile(r"\b(pins?|motors?|servos?|boards?|pwm|serial|ports?|channels?)\b", re.I)
    for module in (protocol, ropaca.sdk):
        for name, thing in vars(module).items():
            fields = getattr(thing, "model_fields", {})
            for word in (name, *fields):
                assert not words.search(word.replace("_", " ")), f"{module.__name__}: {word}"
