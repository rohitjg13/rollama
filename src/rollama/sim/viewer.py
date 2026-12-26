"""Watch a simulation in the browser while it runs."""

import contextlib
import copy
import io
import math
import threading
import time
from collections.abc import Callable, Iterator

import mujoco
import numpy as np
from mujoco.studio import launch_web, messages, plugin, viewer_protocol

from rollama.sim import Simulation, scene
from rollama.types import TICK

# How long to wait for the browser. After that the run starts anyway.
PATIENCE = 15.0


@contextlib.contextmanager
def watch(
    simulation: Simulation, announce: Callable[[str], None], *, open_browser: bool = True
) -> Iterator[None]:
    """Show it live, at the speed of a real arm. `announce` gets the address of the page.

    Only for simulations. Other websites could reach the page while it is open, so it must never be
    able to move a real arm. It only gets copies, so nothing done there changes the run either.
    """
    page = _Page(simulation)
    config = viewer_protocol.ViewerConfig(
        title="rollama",
        gfx="web",
        private=True,  # or else everyone on the network could open it
        max_spectators=0,
        open_browser=open_browser,
    )
    model, data = copy.copy(simulation.model), mujoco.MjData(simulation.model)
    due = 0.0

    def show() -> None:
        nonlocal due
        mujoco.mj_copyData(data, simulation.model, simulation.data)
        viewer.sync(model, data)
        due = max(due + TICK, time.monotonic())
        time.sleep(max(0.0, due - time.monotonic()))

    def show_until(ready: threading.Event, patience: float) -> None:
        give_up = time.monotonic() + patience
        while viewer.is_running() and not ready.is_set() and time.monotonic() < give_up:
            show()

    # MuJoCo prints a box of text here, with a warning that isn't true for a private page.
    with contextlib.redirect_stdout(io.StringIO()):
        viewer = launch_web.launch(config, plugins=[page])
        show_until(page.loaded, math.inf)
    with viewer:
        announce(f"http://localhost:{page.viewer.port}")
        show_until(page.seen, PATIENCE)
        simulation.after_tick = lambda: show() if viewer.is_running() else None
        try:
            yield
        finally:
            simulation.after_tick = lambda: None


class _Page(plugin.ViewerPlugin):  # type: ignore[misc]
    """Runs on the viewer's own thread."""

    def __init__(self, simulation: Simulation) -> None:
        super().__init__()
        self.loaded = threading.Event()
        self.seen = threading.Event()
        # The page wants a point to look at. The view for people points at the middle of the arm.
        camera = simulation.data.camera(scene.SHOW)
        back = camera.xmat.reshape(3, 3)[:, 2]
        self._distance = float(np.linalg.norm(camera.xpos))
        self._middle = camera.xpos - self._distance * back
        self._azimuth = math.degrees(math.atan2(-back[1], -back[0]))
        self._elevation = -math.degrees(math.asin(back[2]))

    @messages.handler  # type: ignore[untyped-decorator]
    def look_from_the_best_side(self, event: messages.PostModelEvent) -> None:
        """Only the start. Whoever is watching can turn the view."""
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
