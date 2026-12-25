#!/usr/bin/env bash
# Returns the website to its previous release. Run as root or as the rollama user.
set -euo pipefail
command=(/usr/bin/python3 /srv/rollama/bin/release.py rollback)
if [ "$(id -un)" = rollama ]; then exec "${command[@]}"; fi
exec runuser -u rollama -- "${command[@]}"
