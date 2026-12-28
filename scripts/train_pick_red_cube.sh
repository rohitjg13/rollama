#!/bin/bash
# Trains `pick-red-cube` on the examples from make_demonstrations.py, with LeRobot 0.7.1.
# usage: train_pick_red_cube.sh DATASET OUTPUT [more options for lerobot-train]
# It starts from random weights, not from ResNet's, and uploads nothing. Without the option for Trackio,
# LeRobot would send its log to Hugging Face if you are logged in there.
set -euo pipefail
data=$1 output=$2
shift 2
exec lerobot-train \
  --dataset.repo_id="local/$(basename "$data")" --dataset.root="$data" --dataset.video_backend=pyav \
  --policy.type=act --policy.pretrained_backbone_weights=null \
  --policy.chunk_size=20 --policy.n_action_steps=10 \
  --policy.push_to_hub=false --save_checkpoint_to_hub=false --trackio.enable=false \
  --output_dir="$output" --seed=1 \
  --steps=100000 --batch_size=8 --save_freq=20000 "$@"
