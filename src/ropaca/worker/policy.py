"""Runs a learned skill's model. Only `load` and `shrunk` need PyTorch, and nothing else in ropaca.

A policy gets numbers and pictures, and gives numbers back. It never hears what they belong to.
"""

import os
import time
from collections.abc import Callable
from typing import Any, Protocol

import numpy as np
from numpy.typing import NDArray

from ropaca import protocol

type Image = NDArray[np.uint8]
type Actions = tuple[tuple[float, ...], ...]
type Policy = Callable[[tuple[float, ...], dict[str, Image]], Actions]

# How often it has to answer before anything moves, to see how long it thinks. The very first answer
# always takes longer, and doesn't count.
REHEARSALS = 5


class Runtime(Protocol):
    def ask[Answer](self, request: protocol.Request[Answer]) -> Answer: ...

    def image(self, shape: tuple[int, int, int], at: int = 0) -> Image: ...


def run(runtime: Runtime, policy: Policy) -> protocol.Result:
    """Look, think and act, until the runtime says that the time is up."""
    actions: Actions = ()
    while (seen := runtime.ask(protocol.Act(actions=actions))) is not None:
        images, at = {}, 0
        for role, shape in seen.images.items():
            images[role] = runtime.image(shape, at)
            at += images[role].size
        actions = policy(seen.state, images)
    return runtime.ask(protocol.CheckSuccess())


def load(job: protocol.LoadPolicy) -> tuple[Policy, protocol.PolicyReady]:
    """Raises an exception if the model in this folder isn't what the skill says it is."""
    os.environ["HF_HUB_OFFLINE"] = "1"  # all it needs is here. This has to come before the imports
    import torch
    from lerobot.configs import PreTrainedConfig
    from lerobot.policies.act.modeling_act import ACTPolicy
    from lerobot.policies.factory import make_pre_post_processors
    from lerobot.policies.utils import prepare_observation_for_inference

    usable = _devices(torch)
    device = job.device or usable[0]
    if device not in usable:
        raise ValueError(f"PyTorch can't use {device} on this computer, only {', '.join(usable)}.")
    config: Any = PreTrainedConfig.from_pretrained(job.folder)
    _check(config, job)
    config.device = device
    # Or else it downloads weights from torchvision, only to replace them with its own.
    config.pretrained_backbone_weights = None
    # Strict, because a model with missing parts would run all the same, with random numbers there.
    model = ACTPolicy.from_pretrained(job.folder, config=config, strict=True)
    before, after = make_pre_post_processors(
        config, job.folder, preprocessor_overrides={"device_processor": {"device": device}}
    )

    def policy(state: tuple[float, ...], images: dict[str, Image]) -> Actions:
        seen: dict[str, Any] = {"observation.state": np.array(state, dtype=np.float32)}
        for role, name in job.images.items():
            seen[name] = shrunk(images[role], *config.image_features[name].shape[1:])
        with torch.inference_mode():
            batch = before(prepare_observation_for_inference(seen, torch.device(device)))
            chunk = after(model.predict_action_chunk(batch)[:, : config.n_action_steps])
        actions = chunk[0].cpu().numpy()
        if not np.isfinite(actions).all():
            raise ValueError("The model answered with something that isn't a number.")
        return tuple(tuple(action) for action in actions.tolist())

    grey = {
        role: np.full((*config.image_features[name].shape[1:], 3), 128, np.uint8)
        for role, name in job.images.items()
    }
    seconds = []
    for _ in range(1 + REHEARSALS):
        began = time.perf_counter()
        policy((0.0,) * job.state, grey)
        seconds.append(time.perf_counter() - began)
    return policy, protocol.PolicyReady(
        device=device, seconds=tuple(seconds[1:]), actions=config.n_action_steps
    )


def _devices(torch: Any) -> list[str]:
    """What can run a model here, the fastest first."""
    there = {"cuda": torch.cuda.is_available(), "mps": torch.backends.mps.is_available()}
    return [*(name for name, usable in there.items() if usable), "cpu"]


def _check(config: Any, job: protocol.LoadPolicy) -> None:
    if config.type != "act":
        raise ValueError(f"It is a {config.type} policy, and only ACT can run yet.")
    if config.temporal_ensemble_coeff is not None:
        raise ValueError("It averages several predictions, and that can't run yet.")
    for what, feature, says in (
        ("takes", config.robot_state_feature, job.state),
        ("gives", config.action_feature, job.action),
    ):
        has = feature.shape[0] if feature else 0
        if has != says:
            raise ValueError(f"It {what} {has} joint numbers, and skill.yaml names {says}.")
    sees, named = set(config.image_features), set(job.images.values())
    if sees != named or config.env_state_feature:
        raise ValueError(f"It sees {sorted(sees)}, and skill.yaml names {sorted(named)}.")


def shrunk(image: Image, height: int, width: int) -> Image:
    """The mean of the pixels that become one, exactly as in the pictures it was trained with."""
    import torch

    tall, wide = image.shape[:2]
    if (tall, wide) == (height, width):
        return image
    if tall * width != wide * height or tall < height:
        raise ValueError(
            f"The camera's pictures are {wide}x{tall}, and can't be shrunk to {width}x{height}."
        )
    pixels = torch.from_numpy(image).permute(2, 0, 1)[None].float()
    small = torch.nn.functional.interpolate(pixels, size=(height, width), mode="area")
    result: Image = small[0].permute(1, 2, 0).round().byte().numpy()
    return result
