"""Webcams, with a stand-in for OpenCV's. Untested on hardware."""

import socket
import struct
import subprocess
import sys
import threading
import urllib.error
import urllib.request
from collections.abc import Iterator
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any

import cv2
import numpy as np
import pytest

from ropaca import cameras
from ropaca.cameras import Webcam
from ropaca.cli.page import Page
from ropaca.own import CameraPlace
from ropaca.types import Camera, now

PLACE = CameraPlace(
    made=datetime.now(UTC),
    width=640,
    height=480,
    focal_px=(560, 561),
    centre_px=(320, 240),
    distortion=[-0.1, 0.03, 0, 0],
    position_mm=(200, 0, 700),
    rotation=(0, 1, 0, 0),
    error_mm=2,
)


class Capture:
    """Stands in for cv2.VideoCapture: every picture is a little brighter than the last one."""

    opens, works, shape = True, True, (480, 640, 3)

    def __init__(self, number: int, system: int) -> None:
        self.asked, self.count, self.released = (number, system), 0, False
        self.opened_by = threading.current_thread()
        self.next = threading.Event()
        cameras_made.append(self)

    def isOpened(self) -> bool:
        return self.opens

    def set(self, _what: int, _value: float) -> bool:
        return True

    def read(self) -> tuple[bool, Any]:
        self.next.wait(0.01)  # a picture every 10 ms
        assert not self.released
        if not self.works:
            return False, None
        self.count += 1
        image = np.zeros(self.shape, np.uint8)
        image[..., 0] = self.count % 256  # blue comes first in OpenCV
        return True, image

    def release(self) -> None:
        self.released = True


cameras_made: list[Capture] = []


@pytest.fixture(autouse=True)
def capture(monkeypatch: pytest.MonkeyPatch) -> Iterator[type[Capture]]:
    kind = type("Capture", (Capture,), {})
    monkeypatch.setattr(cv2, "VideoCapture", kind)
    monkeypatch.setattr(cameras, "START", 0.1)
    cameras_made.clear()
    yield kind
    for made in cameras_made:
        assert made.released  # or its light stays on


def test_it_gives_the_newest_picture_and_the_place() -> None:
    webcam = Webcam(3, PLACE)
    camera: Camera = webcam
    try:
        (made,) = cameras_made
        assert made.asked[0] == 3
        assert made.opened_by is threading.main_thread()  # a Mac needs that to ask for permission
        view = camera.take()
        assert now() - view.time < 0.5
        assert view.image.shape == (480, 640, 3)
        assert view.image[0, 0, 2] > 0 == view.image[0, 0, 0]  # RGB
        assert (view.lens.fx, view.lens.fy, view.lens.cx, view.lens.cy) == (560, 561, 320, 240)
        assert view.lens.distortion == (-0.1, 0.03, 0, 0)
        assert view.position.tolist() == [0.2, 0, 0.7]
        assert view.rotation == pytest.approx(np.diag([1, -1, -1]))

        image, taken = webcam.picture()
        later, after = webcam.picture(after=taken)
        assert after > taken
        assert later[0, 0, 2] > image[0, 0, 2]
    finally:
        webcam.close()


def test_a_camera_that_stops(capture: type[Capture], monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cameras, "STALE", 0.1)
    webcam = Webcam(0, PLACE)
    try:
        _, taken = webcam.picture()
        capture.works = False
        with pytest.raises(OSError, match="stopped sending pictures"):
            webcam.picture(after=taken + 0.05)
        with pytest.raises(OSError, match="stopped sending pictures"):
            webcam.take()  # by now, the last picture is too old
        capture.works = True
        webcam.picture(after=now())
        assert webcam.take().time > taken
    finally:
        webcam.close()


def test_a_camera_without_a_place_has_only_pictures() -> None:
    webcam = Webcam(0)
    try:
        assert webcam.picture()[0].shape == (480, 640, 3)
        with pytest.raises(OSError, match="isn't calibrated"):
            webcam.take()
        webcam.place = PLACE
        assert webcam.take().lens.width == 640
    finally:
        webcam.close()


@pytest.mark.parametrize(
    ("change", "problem"),
    [
        ({"opens": False}, "Camera 0 can't be opened"),
        ({"works": False}, "Camera 0 sends no pictures"),
        ({"shape": (720, 1280, 3)}, "1280 x 720 pixels, and not of 640 x 480"),
    ],
)
def test_cameras_that_cannot_be_used(
    change: dict[str, Any], problem: str, capture: type[Capture]
) -> None:
    for name, value in change.items():
        setattr(capture, name, value)
    with pytest.raises(OSError, match=problem):
        Webcam(0, PLACE)


def test_the_cameras_of_this_computer(monkeypatch: pytest.MonkeyPatch) -> None:
    devices = [SimpleNamespace(cam_idx=i, cam_name=name) for i, name in enumerate(["Lid", "USB"])]
    monkeypatch.setattr(cv2.videoio_registry, "enumerateDevices", lambda _system: devices)
    assert cameras.found() == {0: "Lid", 1: "USB"}


def test_without_opencv_it_says_how_to_get_it(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(sys.modules, "cv2", None)
    with pytest.raises(ImportError, match=r"uv tool install .*\[camera\]"):
        Webcam(0)


def test_opencv_is_only_loaded_when_it_is_needed() -> None:
    code = "import sys, ropaca.cameras, ropaca.calibration.camera\nassert 'cv2' not in sys.modules"
    subprocess.run([sys.executable, "-c", code], check=True)


def test_the_page_answers_nobody_without_the_key(capfd: pytest.CaptureFixture[str]) -> None:
    with Page(lambda address: None, open_browser=False) as page:
        port = int(page.address.split("/")[2].partition(":")[2])
        for path, method in (("", "GET"), ("film", "GET"), ("guessed/film", "GET"), ("", "POST")):
            request = urllib.request.Request(f"http://127.0.0.1:{port}/{path}", method=method)
            with pytest.raises(urllib.error.HTTPError) as error:
                urllib.request.urlopen(request, timeout=5)  # noqa: S310
            error.value.close()
        for _ in range(3):  # someone who hangs up in the middle
            stranger = socket.create_connection(("127.0.0.1", port))
            stranger.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))
            stranger.sendall(b"GE")
            stranger.close()
        with urllib.request.urlopen(page.address, timeout=5) as answer:  # noqa: S310
            assert b"film" in answer.read()
    assert capfd.readouterr() == ("", "")  # whoever watches the arm reads this terminal
