"""Watch simulations in the browser while they run."""

import contextlib
import copy
import io
import math
import threading
import time
from collections.abc import Callable, Iterator
from types import TracebackType
from typing import Any, Self

import mujoco
import numpy as np
from mujoco.studio import launch_web, messages, plugin, viewer_protocol, web_viewer

from ropaca import APP_NAME
from ropaca.sim import Simulation, scene
from ropaca.types import TICK

# It prints "Model changed" for its developers, in the middle of what we say. Only its own `print`
# is replaced by this.
web_viewer.print = lambda *_, **__: None

# How long to wait for the browser. After that the run starts anyway.
PATIENCE = 8.0


class LiveView:
    """One page that shows simulations, one after the other, at the speed of a real arm.

    Only for simulations. Other websites could reach the page while it is open, so it must never be
    able to move a real arm. It only gets copies, so nothing done there changes a run either.
    """

    def __init__(self, announce: Callable[[str], None], *, open_browser: bool = True) -> None:
        """`announce` gets the address of the page."""
        self._announce = announce
        self._open_browser = open_browser
        self._page = _Page()
        self._viewer: Any = None
        self._due = 0.0

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        kind: type[BaseException] | None,
        error: BaseException | None,
        trace: TracebackType | None,
    ) -> None:
        if self._viewer:
            self._viewer.close()

    @contextlib.contextmanager
    def watch(self, simulation: Simulation) -> Iterator[None]:
        model, data = copy.copy(simulation.model), mujoco.MjData(simulation.model)

        def show() -> None:
            if self._viewer.is_running():
                mujoco.mj_copyData(data, simulation.model, simulation.data)
                self._viewer.sync(model, data)
                self._due = max(self._due + TICK, time.monotonic())
                time.sleep(max(0.0, self._due - time.monotonic()))

        self._page.look_at(simulation)
        if self._viewer is None:
            self._open(show)
        simulation.after_tick = show
        try:
            yield
        finally:
            simulation.after_tick = lambda: None

    def _open(self, show: Callable[[], None]) -> None:
        def show_until(ready: threading.Event, patience: float) -> None:
            give_up = time.monotonic() + patience
            while self._viewer.is_running() and not ready.is_set() and time.monotonic() < give_up:
                show()

        config = viewer_protocol.ViewerConfig(
            title=APP_NAME,
            gfx="web",
            private=True,  # or else everyone on the network could open it
            max_spectators=0,
            open_browser=self._open_browser,
        )
        # MuJoCo prints a box of text here, with a warning that isn't true for a private page.
        with contextlib.redirect_stdout(io.StringIO()):
            self._viewer = launch_web.launch(config, plugins=[self._page, _Fixed()])
            show_until(self._page.loaded, math.inf)
        self._announce(f"http://localhost:{self._page.viewer.port}")
        show_until(self._page.seen, PATIENCE)


class _Page(plugin.ViewerPlugin):  # type: ignore[misc]
    """Runs on the viewer's own thread."""

    def __init__(self) -> None:
        super().__init__()
        self.loaded = threading.Event()
        self.seen = threading.Event()

    def look_at(self, simulation: Simulation) -> None:
        # The page wants a point to look at. The view for people points at the middle of the arm.
        camera = simulation.data.camera(scene.SHOW)
        back = camera.xmat.reshape(3, 3)[:, 2]
        self._distance = float(np.linalg.norm(camera.xpos))
        self._middle = camera.xpos - self._distance * back
        self._azimuth = math.degrees(math.atan2(-back[1], -back[0]))
        self._elevation = -math.degrees(math.asin(back[2]))

    @messages.handler  # type: ignore[untyped-decorator]
    def look_from_the_best_side(self, event: messages.PostModelEvent) -> None:
        """Only at the start. Whoever is watching can turn the view."""
        view = self.viewer.camera
        view.type = mujoco.mjtCamera.mjCAMERA_FREE
        view.lookat[:] = self._middle
        view.distance, view.azimuth, view.elevation = self._distance, self._azimuth, self._elevation

    @messages.handler(priority=messages.Priority.LOWEST)  # type: ignore[untyped-decorator]
    def after_loading(self, event: messages.PostModelEvent) -> None:
        self.loaded.set()

    @messages.handler  # type: ignore[untyped-decorator]
    def while_someone_watches(self, event: messages.BuildGuiEvent) -> None:
        """MuJoCo only asks for this while a browser is connected."""
        self.seen.set()


class _Fixed(plugin.SimPlugin):  # type: ignore[misc]
    """The page only shows our own simulation. MuJoCo would open any model that is dropped on it,
    and another website could do that too. A model can name files anywhere on this computer."""

    @messages.handler  # type: ignore[untyped-decorator]
    def open_nothing_else(self, event: messages.LoadModelEvent) -> bool:
        return True
