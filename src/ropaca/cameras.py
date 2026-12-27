"""Real cameras. OpenCV talks to them, and it is an extra, because only real arms need it."""

import math
import sys
import threading
import time
from typing import Any

import numpy as np
from numpy.typing import NDArray

from ropaca import APP_NAME, frames
from ropaca.own import CameraPlace
from ropaca.types import Lens, View, now

type Image = NDArray[np.uint8]

# Seconds. An arm must not work from an older picture, and a webcam makes at least ten a second.
STALE = 0.5
# Some cameras take this long until the first one.
START = 5.0

# OpenCV can reach the same camera in several ways, which number the cameras differently.
SYSTEMS = {"darwin": "CAP_AVFOUNDATION", "win32": "CAP_DSHOW"}


def opencv() -> Any:
    """The module `cv2`. Raises ImportError with a sentence for the user."""
    try:
        import cv2
    except ImportError as error:
        source = f"git+https://github.com/rohitjg13/{APP_NAME}"
        raise ImportError(
            "Cameras need OpenCV, which isn't installed. This adds it: "
            f'`uv tool install "{APP_NAME}[camera] @ {source}"`'
        ) from error
    return cv2


def _system() -> Any:
    return getattr(opencv(), SYSTEMS.get(sys.platform, "CAP_V4L2"))


def found() -> dict[int, str]:
    """The numbers and names of the cameras that this computer has. It doesn't switch them on."""
    devices = opencv().videoio_registry.enumerateDevices(_system())
    return {device.cam_idx: device.cam_name for device in devices}


def number_of(place: CameraPlace, before: int) -> int:
    """The number of a camera that was calibrated as `before`. The numbers change when others are
    plugged in. Raises OSError if it isn't there, or if there are several with its name."""
    there = found()
    if not place.name:
        return before
    same = [number for number, name in there.items() if name == place.name]
    if len(same) != 1:
        raise OSError(
            f"This computer has {len(same) or 'no'} cameras called {place.name}. "
            + (
                "Nobody can tell which one was calibrated, so unplug the others."
                if same
                else "Is it plugged in?"
            )
        )
    return same[0]


def view(image: Image, taken: float, place: CameraPlace) -> View:
    (fx, fy), (cx, cy) = place.focal_px, place.centre_px
    lens = Lens(place.width, place.height, fx, fy, cx, cy, tuple(place.distortion))
    position = np.array(place.position_mm) / 1000
    return View(image, taken, lens, position, frames.matrix(place.rotation))


class Webcam:
    """A Camera, once it has a `place`. Before that, it only has pictures.

    A camera keeps a few pictures waiting, so whoever asks for one now and then gets old ones. That
    is why a thread takes them all and keeps the newest. Always close it.
    """

    def __init__(
        self, number: int, place: CameraPlace | None = None, *, width: int = 640, height: int = 480
    ) -> None:
        """Raises OSError with a sentence for the user. A `place` also decides the size.

        Call this on the main thread. On a Mac, only that one can ask the user for permission.
        """
        cv2 = opencv()
        if place:
            width, height = place.width, place.height
        self.place = place
        self._name, self._newest = f"Camera {number}", (np.empty((0, 0, 3), np.uint8), -math.inf)
        self._news, self._closing = threading.Condition(), False
        self._capture = cv2.VideoCapture(number, _system())
        if not self._capture.isOpened():
            self._capture.release()
            may = " The terminal also needs permission: see System Settings, Privacy & Security."
            raise OSError(
                f"{self._name} can't be opened. Is it plugged in, and does no other program use it?"
                + (may if sys.platform == "darwin" else "")
            )
        self._capture.set(cv2.CAP_PROP_FRAME_WIDTH, width)
        self._capture.set(cv2.CAP_PROP_FRAME_HEIGHT, height)
        self._thread = threading.Thread(target=self._watch, name=self._name, daemon=True)
        self._thread.start()
        image, taken = self._wait(-math.inf, START)
        high, wide, _ = image.shape
        if taken == -math.inf:
            self.close()
            raise OSError(f"{self._name} sends no pictures. Unplug it, and plug it in again.")
        if place and (wide, high) != (width, height):
            self.close()
            raise OSError(
                f"{self._name} makes pictures of {wide} x {high} pixels, and not of {width} x "
                f"{height} as when it was calibrated. Is it another camera? Then calibrate it."
            )

    def picture(self, after: float = -math.inf) -> tuple[Image, float]:
        """The newest picture (RGB) and its time. If that isn't later than `after`, it waits for the
        next one. Raises OSError if there is no new one for half a second."""
        image, taken = self._wait(after, STALE)
        if taken <= after or now() - taken > STALE:
            raise OSError(
                f"{self._name} has stopped sending pictures. Is its cable loose, or is another "
                "program using it?"
            )
        return image, taken

    def _wait(self, after: float, seconds: float) -> tuple[Image, float]:
        with self._news:
            self._news.wait_for(lambda: self._newest[1] > after, seconds)
            return self._newest

    def take(self) -> View:
        image, taken = self.picture()
        place = self.place
        if place is None:
            raise OSError(f"{self._name} isn't calibrated, so nobody knows where it stands.")
        return view(image, taken, place)

    def close(self) -> None:
        self._closing = True
        self._thread.join(1)  # a camera that is gone may never answer, and then this has to do

    def _watch(self) -> None:
        cv2 = opencv()
        while not self._closing:
            good, image = self._capture.read()
            if not good:
                time.sleep(0.01)  # it may come back, and until then the last picture gets old
                continue
            newest = (cv2.cvtColor(image, cv2.COLOR_BGR2RGB), now())
            with self._news:
                self._newest = newest
                self._news.notify_all()
        # Not in `close`, because OpenCV crashes if this happens while it reads.
        self._capture.release()
