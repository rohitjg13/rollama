"""The pictures of the README: what the camera sees, the corrected picture, and a real one from the
training's place.

    uv run --group media python experiments/any-camera/draw.py experiments/any-camera/pictures.jpg
"""

import contextlib
import os
import sys
import tempfile
from collections.abc import Iterator

import numpy as np
import stand
from measure import FIRST, moments
from PIL import Image

from ropaca import library, recorder
from ropaca.runtime.run import Options, replay, simulate
from ropaca.sim import Simulation

# Right, away from the arm and up, in metres. Then a turn to the right, in degrees.
ROWS = [((0.10, 0, 0), 0), ((0, 0.10, 0), 10), ((-0.30, 0, 0), 0), ((0, 0, 0.30), 0)]
SMALL = 2  # times smaller than the camera's


def main() -> None:
    robot, (folder, skill) = library.arm(stand.ARM), library.skill("pick-cube")
    params = {"object": "red cube", "speed": 0.5}
    rows = []
    with tempfile.TemporaryDirectory() as home:
        os.environ["ROPACA_HOME"] = home
        run = simulate(stand.ARM, robot, folder, skill, params, Options(seed=FIRST))
        targets = recorder.targets(run)
    above = moments(targets, run.seconds)[1]

    @contextlib.contextmanager
    def watch(simulation: Simulation) -> Iterator[None]:
        yield
        eye = simulation.cameras["front"]
        stand.put(simulation)
        real = eye.take().image
        for (right, away, up), turned in ROWS:
            # Seen from the camera, its right is the arm's left.
            stand.put(simulation, (away, right, up), stand.rotation((0, 1, 0), turned))
            view = eye.take()
            rows.append(np.hstack([view.image, stand.corrected(view).image, real]))

    replay(run, robot, targets[: above + 1], show=watch)
    picture = Image.fromarray(np.vstack(rows)).reduce(SMALL)
    picture.save(sys.argv[1], quality=80)


if __name__ == "__main__":
    main()
