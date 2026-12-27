"""Stands in for a person with a leader arm: every joint swings around its place at home."""

import math
from dataclasses import dataclass
from typing import Any

from lerobot.teleoperators import Teleoperator, TeleoperatorConfig

from ropaca import adapter, library

ROBOT = library.arm("so101")
NAMES = [f"{name}.pos" for name in adapter.names(ROBOT)]
HOMES = dict(zip(NAMES, [*map(math.degrees, ROBOT.home), 50], strict=True))


@TeleoperatorConfig.register_subclass("waves")
@dataclass
class WavesConfig(TeleoperatorConfig):  # type: ignore[misc]
    pass


class Waves(Teleoperator):  # type: ignore[misc]
    config_class, name = WavesConfig, "waves"
    is_connected, is_calibrated, calls = False, True, 0
    feedback_features: dict[str, Any] = {}  # noqa: RUF012

    @property
    def action_features(self) -> dict[str, Any]:
        return dict.fromkeys(NAMES, float)

    def get_action(self) -> dict[str, float]:
        self.calls += 1
        swing = 15 * math.sin(self.calls / 15)
        return {name: home + swing for name, home in HOMES.items()}

    def connect(self, calibrate: bool = True) -> None:
        self.is_connected = True

    def disconnect(self) -> None:
        self.is_connected = False

    def calibrate(self) -> None: ...
    def configure(self) -> None: ...
    def send_feedback(self, feedback: dict[str, Any]) -> None: ...
