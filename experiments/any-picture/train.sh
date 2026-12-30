#!/bin/bash
# The whole training: the eye first, and then the network. If it was interrupted, the same command
# goes on from the last version that was saved.
#
#   experiments/any-picture/train.sh DATA OUTPUT
#
# DATA is what examples.py has made. The versions end up in OUTPUT/trained/checkpoints. `python` and
# `lerobot-train` have to be those of an environment with LeRobot. Nothing is up- or downloaded.
# If the examples were made with `--glass`, put GLASS=--glass in front of it.
set -euo pipefail
data=$1 output=$2
shift 2
export HF_HUB_OFFLINE=1

last=$output/trained/checkpoints/last/pretrained_model/train_config.json
if [ -f "$last" ]; then
  exec lerobot-train --config_path="$last" --resume=true "$@"
fi
if [ ! -f "$output/begin/model.safetensors" ]; then
  python "$(dirname "$0")/eye.py" "$data" "$output" ${GLASS:-}
fi
rm -rf "$output/trained"  # from a start that didn't get as far as its first version
exec lerobot-train \
  --policy.path="$output/begin" --policy.pretrained_backbone_weights=null \
  --policy.optimizer_lr=5e-5 --policy.optimizer_lr_backbone=1e-5 \
  --policy.push_to_hub=false --save_checkpoint_to_hub=false --trackio.enable=false \
  --dataset.repo_id=local/any-picture --dataset.root="$data" --dataset.video_backend=pyav \
  --output_dir="$output/trained" --seed=1 --steps=100000 --batch_size=8 \
  --save_freq=10000 --log_freq=500 --num_workers=2 "$@"
