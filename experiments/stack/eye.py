"""Teaches the eye of a network that already picks up the red cube to see the blue one as well.

    python experiments/stack/eye.py SCENES DATA NETWORK OUTPUT

SCENES and DATA are what scenes.py and redraw.py have made. NETWORK is the folder `pretrained_model`
that it begins with. OUTPUT/begin is then the same network with the new eye. The red cube only
counts until the hand closes, because after that it is no longer where it lay. It needs LeRobot, and
4 GB of disk for as long as it runs.
"""

import argparse
import json
import math
import shutil
import sys
import time
from pathlib import Path

import numpy as np
import torch
from lerobot.datasets.lerobot_dataset import LeRobotDataset
from lerobot.policies.act.modeling_act import ACTPolicy
from redraw import phases  # this folder's own, so before the other folder comes first

sys.path.insert(0, str(Path(__file__).parents[1] / "any-picture"))

import eye as first

COLOURS = ("red", "blue")
EVERY, EPOCHS, FASTEST = 8, 6, 3e-4
GOOD = 4.0  # mm, in new scenes and in the middle case. Without that, no training is worth it


def lies(scenes: Path) -> tuple[np.ndarray, np.ndarray]:
    """For each example and colour: x, y, and the cosine and sine of four times the turn. And which
    examples to hold back."""
    files = sorted(scenes.glob("*.npz"), key=lambda file: int(file.stem[-7:]))
    arms, cubes = np.array([file.stem.rpartition("-")[0] for file in files]), []
    for file in files:
        things = {thing["colour"]: thing for thing in map(json.loads, np.load(file)["objects"])}
        both = [things[colour] for colour in COLOURS]
        turns = [4 * thing["turn"] for thing in both]
        cubes.append(
            [
                [*thing["position"][:2], math.cos(turn), math.sin(turn)]
                for thing, turn in zip(both, turns, strict=True)
            ]
        )
    held = np.zeros(len(files), bool)
    for arm in np.unique(arms):
        held[np.flatnonzero(arms == arm)[-first.HELD :]] = True
    return np.array(cubes, np.float32), held


def main() -> None:
    parser = argparse.ArgumentParser()
    for name in ("scenes", "data", "network", "output"):
        parser.add_argument(name, type=Path)
    parser.add_argument("--epochs", type=int, default=EPOCHS)
    parser.add_argument("--more", type=Path, help="the eye.pt of an eye that wasn't good enough")
    asked = parser.parse_args()
    device = "mps" if torch.backends.mps.is_available() else "cpu"
    dataset = LeRobotDataset("local/x", root=asked.data, video_backend="pyav")
    table = dataset.hf_dataset.with_format("numpy")
    state, episode = (np.stack(table[name]) for name in (first.STATE, "episode_index"))
    cubes, held = lies(asked.scenes)
    assert len(cubes) == dataset.num_episodes  # noqa: S101
    counts = np.ones((len(state), 2), np.float32)
    for number in np.unique(episode):
        mine = np.flatnonzero(episode == number)
        counts[mine[phases(state[mine, -1])[1] :], 0] = 0
    state, began = state[:, [0, 1, 2, 5, 3, 4]], time.time()
    pick = np.arange(0, len(state), EVERY)
    asked.output.mkdir(parents=True, exist_ok=True)
    file = asked.output / "pictures.npy"
    pictures = np.lib.format.open_memmap(file, "w+", np.uint8, (len(pick), 3, 240, 320))
    for number, index in enumerate(pick):
        image = dataset[int(index)][first.PICTURE].numpy()
        pictures[number] = (image * 255).round().astype(np.uint8)
    print(f"{len(pick)} pictures, {time.time() - began:.0f} s", flush=True)

    middle = [*cubes[..., :2].mean((0, 1)), 0, 0]
    middle = torch.tensor([*middle, *middle, *state.mean(axis=0)])
    size = torch.tensor([*[first.NEAR, first.NEAR, 1, 1] * 2, *state.std(axis=0)])
    truth = [torch.from_numpy(cubes[episode[pick], n]) for n in (0, 1)]
    truth.append(torch.from_numpy(state[pick].astype(np.float32)))
    counts = counts[pick]
    usual = torch.tensor([0.485, 0.456, 0.406], device=device).view(3, 1, 1)
    range_ = torch.tensor([0.229, 0.224, 0.225], device=device).view(3, 1, 1)
    pixel, shuffled = first.onto_picture(), torch.Generator().manual_seed(1)

    def batch(rows: np.ndarray, *, change: bool) -> tuple[torch.Tensor, ...]:
        rows = np.sort(rows)
        images = torch.from_numpy(np.ascontiguousarray(pictures[rows])).to(device).float() / 255
        poses = [part[rows] for part in truth]
        if change:
            images, poses = first.rearranged(images, poses, pixel, shuffled, first.AS_IT_IS)
        wanted = ((torch.cat(poses, 1) - middle) / size).float()
        return images, wanted.to(device), torch.from_numpy(counts[rows]).to(device)

    torch.manual_seed(1)
    policy = ACTPolicy.from_pretrained(asked.network)
    eye = first.Eye(4 + state.shape[1])
    eye.body.load_state_dict(policy.model.backbone.state_dict(), strict=False)
    if asked.more:
        eye.load_state_dict(torch.load(asked.more))
    eye.to(device)
    chance = np.random.default_rng(1)
    train, test = (np.flatnonzero(held[episode[pick]] == part) for part in (False, True))
    steps = len(train) // first.BATCH
    optimizer = torch.optim.AdamW(eye.parameters(), FASTEST, weight_decay=1e-4)
    plan = torch.optim.lr_scheduler.OneCycleLR(optimizer, FASTEST, total_steps=asked.epochs * steps)
    for epoch in range(asked.epochs):
        eye.train()
        order = chance.permutation(train)
        for step in range(steps):
            rows = order[step * first.BATCH : (step + 1) * first.BATCH]
            images, wanted, counted = batch(rows, change=True)
            images = images * (0.8 + 0.4 * torch.rand(len(images), 1, 1, 1, device=device))
            images = images + 0.02 * torch.randn_like(images)
            off = (eye((images - usual) / range_) - wanted).abs()
            each = off[:, :8].view(-1, 2, 4).mean(2)
            colours = (each * counted).sum(0) / counted.sum(0).clamp(1)  # red counts less often
            loss = colours.mean() + 0.3 * off[:, 8:].mean()
            optimizer.zero_grad()
            loss.backward()
            optimizer.step()
            plan.step()
        eye.eval()
        far: tuple[list[float], list[float]] = ([], [])
        with torch.no_grad():
            for start in range(0, len(test), first.BATCH):
                images, wanted, counted = batch(test[start : start + first.BATCH], change=False)
                off = eye((images - usual) / range_) - wanted
                for n in (0, 1):
                    away = 1000 * first.NEAR * off[:, 4 * n : 4 * n + 2].norm(dim=1)
                    far[n].extend(away[counted[:, n] > 0].cpu().tolist())
        said = ", ".join(
            f"{colour} {np.median(those):.1f} mm off (9 of 10: {np.quantile(those, 0.9):.1f})"
            for colour, those in zip(COLOURS, far, strict=True)
        )
        done = f"round {epoch + 1} of {asked.epochs}: in new scenes, {said}"
        print(f"{done}, {time.time() - began:.0f} s", flush=True)
    file.unlink()
    torch.save(eye.state_dict(), asked.output / "eye.pt")
    learnt = {n: p.cpu() for n, p in eye.body.state_dict().items() if "num_batches" not in n}
    policy.model.backbone.load_state_dict(learnt)
    shutil.copytree(asked.network, asked.output / "begin", dirs_exist_ok=True)
    policy.save_pretrained(asked.output / "begin")
    if max(map(np.median, far)) > GOOD:
        sys.exit(f"Not good enough: it takes {GOOD:g} mm for both.")


if __name__ == "__main__":
    main()
