#!/usr/bin/env bash
# Returns the website to its previous release. Run as root or as the ropaca user.
set -euo pipefail
command=(/usr/bin/python3 /srv/ropaca/bin/release.py rollback)
if [ "$(id -un)" = ropaca ]; then exec "${command[@]}"; fi
exec runuser -u ropaca -- "${command[@]}"
