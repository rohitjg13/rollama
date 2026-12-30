"""Gives the network an eye before it learns to move.

    python experiments/any-picture/eye.py DATA OUTPUT
    python experiments/any-picture/eye.py DATA OUTPUT --more 5

ACT looks with a ResNet-18, and LeRobot's ACT can hardly teach one that begins with random numbers.
So this one first learns, on the same pictures, where the red cube is, how it is turned, and where
the drawn hand is. Nothing is downloaded. OUTPUT/begin is then a policy that sees and can't move
yet, with ACT's settings and the scales of these examples. It needs LeRobot, and 2.5 GB of disk for
as long as it runs. If the eye isn't good enough in new scenes, it says so and ends with an error.
Then `--more` gives it some more rounds, in small steps and with less rearranging.
"""

import argparse
import json
import math
import sys
import time
from pathlib import Path

import numpy as np
import torch
import torchvision
from lerobot.configs import FeatureType
from lerobot.datasets.lerobot_dataset import LeRobotDataset
from lerobot.policies import make_pre_post_processors
from lerobot.policies.act.configuration_act import ACTConfig
from lerobot.policies.act.modeling_act import ACTPolicy
from lerobot.utils.feature_utils import dataset_to_policy_features
from torch import nn

from ropaca.perception.standard import HEIGHT, HIGH, WIDE, camera

sys.path.insert(0, str(Path(__file__).parents[1] / "any-arm"))

from hand import AREA

NOT_YET = "eye-not-good-enough.pt"
PICTURE, STATE = "observation.images.front", "observation.state"
EVERY = 6  # of the pictures, one, because its neighbours look nearly the same
HELD = 12  # examples of each arm that it is only judged with
BATCH, FASTEST, SLOWER = 32, 1e-3, 1e-4
LOOKED_AT = 4  # of its points
NEAR = 0.05  # metres, so that the numbers it learns are about 1
ACTIONS, CARRIED_OUT = 20, 10
# In new scenes, in the middle case. With a worse eye, the network isn't worth training.
GOOD_PLACE, GOOD_TURN = 3.0, 8.0  # millimetres and degrees
# How far the table is moved and turned for each picture, at most: metres, and radians.
MOVED, TURNED = 0.04, 0.4
AS_IT_IS, AS_IT_IS_LATER = 1 / 3, 2 / 3  # of the pictures, and with `--more`
CENTRE = 0.24, 0.0  # metres: what it turns about, in the middle of where cubes lie


class Eye(nn.Module):
    """A ResNet-18, and a small head that is thrown away in the end.

    The head finds some points in the picture. Where a point is says where a thing is, and what the
    ResNet makes of the picture there says how it is turned.
    """

    def __init__(self, numbers: int) -> None:
        super().__init__()
        self.body = torchvision.models.resnet18(weights=None)
        self.body.fc = nn.Identity()
        self.points, self.looks = nn.Conv2d(512, 32, 1), nn.Conv2d(512, 32, 1)
        self.head = nn.Sequential(
            nn.Linear(2 * 32 + LOOKED_AT * 32, 256), nn.ReLU(), nn.Linear(256, 4 + numbers)
        )

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        body = self.body
        x = body.maxpool(body.relu(body.bn1(body.conv1(x))))
        whole = body.layer4(body.layer3(body.layer2(body.layer1(x))))
        x = self.points(whole)
        count, channels, high, wide = x.shape
        light = x.flatten(2).softmax(-1).view(count, channels, high, wide)
        down = torch.linspace(-1, 1, high, device=x.device)
        across = torch.linspace(-1, 1, wide, device=x.device)
        places = [(light.sum(2) * across).sum(-1), (light.sum(3) * down).sum(-1)]
        there = torch.einsum("nphw,nchw->npc", light[:, :LOOKED_AT], self.looks(whole))
        return self.head(torch.cat([*places, there.flatten(1)], 1))


def scenes(data: Path) -> tuple[np.ndarray, np.ndarray]:
    """For each example, how the red cube lies, and whether to hold it back.

    That is x and y in metres, and the cosine and sine of four times its turn, all in the base
    frame. The network says it in the same way, and the standard camera always stands in the same
    place there. A cube that has made a quarter turn looks the same, and gets the same numbers.
    """
    files = sorted((data / "scenes").glob("*.npz"), key=lambda file: int(file.stem.split("-")[-1]))
    arms = np.array([file.stem.rpartition("-")[0] for file in files])
    cubes = []
    for file in files:
        things = map(json.loads, np.load(file)["objects"])
        red = next(thing for thing in things if thing["colour"] == "red")
        four = 4 * red["turn"]
        cubes.append([*red["position"][:2], math.cos(four), math.sin(four)])
    held = np.zeros(len(files), bool)
    for arm in np.unique(arms):
        held[np.flatnonzero(arms == arm)[-HELD:]] = True
    return np.array(cubes, np.float32), held


def onto_picture() -> torch.Tensor:
    """From a place x, y at the height of a cube's middle to its pixel in the standard picture."""
    lens, position, rotation = camera(AREA)
    sees = np.array([[lens.fx, 0, lens.cx], [0, lens.fy, lens.cy], [0, 0, 1]]) @ rotation.T
    plane = np.column_stack([np.eye(3)[:, :2], np.array([0, 0, HEIGHT]) - position])
    return torch.tensor(sees @ plane, dtype=torch.float32)


def rearranged(
    images: torch.Tensor,
    poses: list[torch.Tensor],
    pixel: torch.Tensor,
    chance: torch.Generator,
    as_it_is: float,
) -> tuple[torch.Tensor, list[torch.Tensor]]:
    """The same table, but moved and turned at random, and half of the time mirrored. Some of the
    pictures stay as they are.

    There are only a few hundred cubes to learn from, and this makes a new one of each every time.
    What isn't flat on the table leans in a new direction, as it does with a moved camera. `poses`
    are rows that begin with x and y, and end with the cosine and sine of four times a turn.
    """
    count, device = len(images), images.device
    random = torch.rand(count, 4, generator=chance) * 2 - 1
    random[torch.rand(count, generator=chance) < as_it_is] = 0
    turn, mirror = random[:, 0] * TURNED, torch.where(random[:, 1] < 0, -1.0, 1.0)
    c, s, centre = turn.cos(), turn.sin(), torch.tensor(CENTRE)
    # First mirrored left and right, then turned about the centre, then moved.
    turned = torch.stack([torch.stack([c, -s * mirror], 1), torch.stack([s, c * mirror], 1)], 1)
    moved = centre - turned @ centre + random[:, 2:] * MOVED
    ways = torch.eye(3).repeat(count, 1, 1)
    ways[:, :2, :2], ways[:, :2, 2] = turned, moved
    # For each pixel of the new picture, its place in the old one.
    back = pixel @ torch.linalg.inv(ways) @ torch.linalg.inv(pixel)
    rows, columns = torch.meshgrid(torch.arange(HIGH), torch.arange(WIDE), indexing="ij")
    there = torch.stack([columns, rows, torch.ones_like(rows)], -1).float().view(-1, 3)
    old = there @ back.transpose(1, 2)
    old = old[..., :2] / old[..., 2:] / torch.tensor([WIDE - 1, HIGH - 1]) * 2 - 1
    # Beyond the edge, the colour at the edge goes on.
    grid = old.clamp(-1, 1).view(count, HIGH, WIDE, 2).to(device)
    images = nn.functional.grid_sample(images, grid, align_corners=True)
    changed = []
    for pose in poses:
        place = (turned @ pose[:, :2, None])[..., 0] + moved
        cosine, sine = pose[:, -2], pose[:, -1] * mirror
        c4, s4 = (4 * turn).cos(), (4 * turn).sin()
        four = torch.stack([cosine * c4 - sine * s4, sine * c4 + cosine * s4], 1)
        changed.append(torch.cat([place, pose[:, 2:-2], four], 1))
    return images, changed


def learn(
    data: Path, out: Path, epochs: int, device: str, *, go_on: bool = False
) -> dict[str, torch.Tensor]:
    dataset = LeRobotDataset("local/x", root=data, video_backend="pyav")
    table = dataset.hf_dataset.with_format("numpy")
    state, episode = (np.stack(table[name]) for name in (STATE, "episode_index"))
    cube, held = scenes(data)
    assert len(cube) == dataset.num_episodes  # noqa: S101
    # Until the gripper closes, the cube is where it was.
    before = np.zeros(len(state), bool)
    for number in np.unique(episode):
        mine = np.flatnonzero(episode == number)
        opening = state[mine, -1]
        opened = int(np.argmax(opening > 0.9 * opening.max()))
        shut = opened + int(np.argmax(opening[opened:] < 0.8 * opening.max()))
        before[mine[:shut]] = True

    state = state[:, [0, 1, 2, 5, 3, 4]]  # with its turn at the end
    pick = np.arange(0, len(state), EVERY)
    file, began = out / "pictures.npy", time.time()
    pictures = np.lib.format.open_memmap(file, "w+", np.uint8, (len(pick), 3, 240, 320))
    for number, index in enumerate(pick):
        pictures[number] = (dataset[int(index)][PICTURE].numpy() * 255).round().astype(np.uint8)
    print(f"{len(pick)} pictures, {time.time() - began:.0f} s", flush=True)

    middle = torch.tensor([*cube[:, :2].mean(axis=0), 0, 0, *state.mean(axis=0)])
    size = torch.tensor([NEAR, NEAR, 1, 1, *state.std(axis=0)])
    truth = [
        torch.from_numpy(part.astype(np.float32)) for part in (cube[episode[pick]], state[pick])
    ]
    counts = before[pick].astype(np.float32)
    usual = torch.tensor([0.485, 0.456, 0.406], device=device).view(3, 1, 1)
    range_ = torch.tensor([0.229, 0.224, 0.225], device=device).view(3, 1, 1)

    pixel, shuffled = onto_picture(), torch.Generator().manual_seed(1)

    def batch(
        rows: np.ndarray, *, change: bool = False
    ) -> tuple[torch.Tensor, torch.Tensor, torch.Tensor]:
        rows = np.sort(rows)
        images = torch.from_numpy(np.ascontiguousarray(pictures[rows])).to(device).float() / 255
        poses = [part[rows] for part in truth]
        if change:
            part = AS_IT_IS_LATER if go_on else AS_IT_IS
            images, poses = rearranged(images, poses, pixel, shuffled, part)
        wanted = ((torch.cat(poses, 1) - middle) / size).float()
        return images, wanted.to(device), torch.from_numpy(counts[rows]).to(device)

    torch.manual_seed(1)
    eye, chance = Eye(state.shape[1]).to(device), np.random.default_rng(1)
    train, test = (np.flatnonzero(held[episode[pick]] == part) for part in (False, True))
    steps = len(train) // BATCH
    optimizer = torch.optim.AdamW(eye.parameters(), SLOWER, weight_decay=1e-4)
    plan: torch.optim.lr_scheduler.LRScheduler
    if go_on:
        eye.load_state_dict(torch.load(out / NOT_YET, map_location=device))
        plan = torch.optim.lr_scheduler.CosineAnnealingLR(optimizer, epochs * steps)
    else:
        plan = torch.optim.lr_scheduler.OneCycleLR(optimizer, FASTEST, total_steps=epochs * steps)
    for epoch in range(epochs):
        eye.train()
        order = chance.permutation(train)
        for step in range(steps):
            images, wanted, counted = batch(order[step * BATCH : (step + 1) * BATCH], change=True)
            brighter = 0.8 + 0.4 * torch.rand(len(images), 1, 1, 1, device=device)
            images = images * brighter + 0.02 * torch.randn_like(images)
            off = (eye((images - usual) / range_) - wanted).abs()
            loss = (off[:, :4].mean(1) * counted).sum() / counted.sum().clamp(1)
            loss = loss + 0.3 * off[:, 4:].mean()
            optimizer.zero_grad()
            loss.backward()
            optimizer.step()
            plan.step()
        eye.eval()
        far: list[float] = []
        turned: list[float] = []
        with torch.no_grad():
            for start in range(0, len(test), BATCH):
                images, wanted, counted = batch(test[start : start + BATCH])
                said, clear = eye((images - usual) / range_), counted > 0
                off = (said - wanted)[:, :2].norm(dim=1)
                far += (1000 * NEAR * off)[clear].cpu().tolist()
                said, wanted = said[clear].cpu(), wanted[clear].cpu()
                four = torch.atan2(said[:, 3], said[:, 2]) - torch.atan2(wanted[:, 3], wanted[:, 2])
                turned += torch.atan2(four.sin(), four.cos()).abs().rad2deg().div(4).tolist()
        print(
            f"round {epoch + 1} of {epochs}: in new scenes, the cube is {np.median(far):.1f} mm "
            f"off (9 of 10: {np.quantile(far, 0.9):.1f}) and its turn {np.median(turned):.1f} "
            f"degrees ({np.quantile(turned, 0.9):.1f}), {time.time() - began:.0f} s",
            flush=True,
        )
    file.unlink()
    if np.median(far) > GOOD_PLACE or np.median(turned) > GOOD_TURN:
        torch.save(eye.state_dict(), out / NOT_YET)
        sys.exit(f"Not good enough: it takes {GOOD_PLACE:g} mm and {GOOD_TURN:g} degrees.")
    learnt = eye.body.state_dict().items()
    return {name: part.cpu() for name, part in learnt if "num_batches" not in name}


def begin(data: Path, out: Path, eye: dict[str, torch.Tensor], device: str) -> None:
    dataset = LeRobotDataset("local/x", root=data, video_backend="pyav")
    features = dataset_to_policy_features(dataset.meta.features)
    gives = {name: what for name, what in features.items() if what.type is FeatureType.ACTION}
    config = ACTConfig(
        input_features={name: what for name, what in features.items() if name not in gives},
        output_features=gives,
        chunk_size=ACTIONS,
        n_action_steps=CARRIED_OUT,
        pretrained_backbone_weights=None,
        device="cpu",
        push_to_hub=False,
    )
    torch.manual_seed(1)
    policy = ACTPolicy(config)
    policy.model.backbone.load_state_dict(eye)  # strict, so all of it has to be there
    config.device = device  # `lerobot-train` goes on where this says
    for part in make_pre_post_processors(config, dataset_stats=dataset.meta.stats):
        part.save_pretrained(out)
    policy.save_pretrained(out)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("data", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--epochs", type=int, default=15)
    parser.add_argument("--more", type=int, help="rounds for an eye that wasn't good enough")
    parser.add_argument("--device")
    asked = parser.parse_args()
    there = {"cuda": torch.cuda.is_available(), "mps": torch.backends.mps.is_available()}
    device = asked.device or next((name for name, usable in there.items() if usable), "cpu")
    asked.output.mkdir(parents=True, exist_ok=True)
    kept = asked.output / "eye.pt"
    if not kept.exists():
        rounds, go_on = asked.more or asked.epochs, bool(asked.more)
        torch.save(learn(asked.data, asked.output, rounds, device, go_on=go_on), kept)
    begin(asked.data, asked.output / "begin", torch.load(kept), device)


if __name__ == "__main__":
    main()
