#!/usr/bin/env bash
# Builds the website into the folder given as the first argument.
set -euo pipefail
cd "$(dirname "$0")"
mkdir -p "$1/index"
cp index.html style.css reach.js page.js icon.svg pick-cube.webp pick-cube-still.webp "$1/"
cp ../registry/index.json "$1/index/v1.json"  # ropaca downloads this one
