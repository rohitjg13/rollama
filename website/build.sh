#!/usr/bin/env bash
# Builds the website into the folder given as the first argument.
# Needs Node 22.17 or later. Everything else goes into a folder that is removed at the end.
set -euo pipefail
mkdir -p "$1"
output=$(cd "$1" && pwd)
cd "$(dirname "$0")"

# Beside this folder, because the pages are made from ../docs. Not in /tmp, which can be in memory.
work=$(mktemp -d "$(cd .. && pwd)/website-build-XXXXXX")
trap 'rm -rf "$work"' EXIT
cp -R package.json package-lock.json vite.config.js src static "$work"
cd "$work"
mkdir tmp

export HOME=$work TMPDIR=$work/tmp npm_config_cache=$work/cache
export npm_config_audit=false npm_config_fund=false npm_config_update_notifier=false
# The server allows 512 MB for everything together. This keeps the build near half of that.
export NODE_OPTIONS="--max-old-space-size=192 --max-semi-space-size=2" RAYON_NUM_THREADS=1
npm ci --ignore-scripts --omit=dev
rm -r node_modules/typescript # only the type check in CI needs it, but SvelteKit loads it if it is there
node_modules/.bin/vite build
# SvelteKit also writes scripts and data for pages that it starts in the browser. We have none.
find build \( -name __data.json -o -path '*/_app/*.js' \) -delete
mv build/404/index.html build/404.html
find build -type d -empty -delete
cp -R build/. "$output/"

# The list of shared skills, which ropaca itself downloads. It stays as it is, byte for byte.
mkdir -p "$output/index"
cp ../registry/index.json "$output/index/v1.json"
