#!/usr/bin/env bash
# Builds the website into the folder given as the first argument.
set -euo pipefail
cd "$(dirname "$0")"
mkdir -p "$1"
cp index.html style.css reach.js page.js icon.svg pick-cube.webp pick-cube-still.webp "$1/"
