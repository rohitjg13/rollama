"""Makes a small ACT model whose weights are random, so nobody has trained it and it can't do
anything. Runs in the environment of learned skills: `python tiny_policy.py <folder>`. With `hand`
after that, its numbers are places of the hand."""

import json
import sys
from pathlib import Path

import torch
from lerobot.configs import FeatureType, PolicyFeature
from lerobot.policies.act.configuration_act import ACTConfig
from lerobot.policies.act.modeling_act import ACTPolicy
from lerobot.policies.factory import make_pre_post_processors

FRONT = "observation.images.front"
# In the middle of what an SO-101 does, in degrees, and the gripper from 0 to 100.
MEAN, SPREAD = [0.0, -40.0, 50.0, 60.0, 0.0, 50.0], [10.0] * 6
if "hand" in sys.argv:  # in metres, somewhere in front of any arm
    MEAN, SPREAD = [0.25, 0.0, 0.1, 0.7, 0.0, 0.5], [0.1, 0.1, 0.05, 0.5, 0.5, 0.5]

folder = Path(sys.argv[1])
torch.manual_seed(1)
config = ACTConfig(
    input_features={
        "observation.state": PolicyFeature(FeatureType.STATE, (6,)),
        FRONT: PolicyFeature(FeatureType.VISUAL, (3, 240, 320)),
    },
    output_features={"action": PolicyFeature(FeatureType.ACTION, (6,))},
    chunk_size=20,
    n_action_steps=10,
    dim_model=64,
    n_heads=4,
    dim_feedforward=128,
    n_encoder_layers=1,
    use_vae=False,
    pretrained_backbone_weights=None,
    device="cpu",
)
numbers = {"mean": torch.tensor(MEAN), "std": torch.tensor(SPREAD)}
colours = {"mean": torch.full((3, 1, 1), 0.5), "std": torch.full((3, 1, 1), 0.25)}
stats = {"observation.state": numbers, "action": numbers, FRONT: colours}
ACTPolicy(config).save_pretrained(folder)
for steps in make_pre_post_processors(config, dataset_stats=stats):
    steps.save_pretrained(folder)

# As in a model that somebody trained. ropaca must not download these weights when it loads it.
file = folder / "config.json"
saved = json.loads(file.read_text())
saved["pretrained_backbone_weights"] = "ResNet18_Weights.IMAGENET1K_V1"
file.write_text(json.dumps(saved))
