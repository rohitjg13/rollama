#!/usr/bin/env bash
# Sets up the rollama website on a Debian server, or repairs it. Run as root. Safe to run twice.
# It adds one site to nginx and leaves every other site alone.
set -euo pipefail
cd "$(dirname "$0")"
domain=${ROLLAMA_DOMAIN:-rollama.rohitjg.com}
root=/srv/rollama
site=/etc/nginx/sites-available/$domain
enabled=/etc/nginx/sites-enabled/$domain
[ "$(id -u)" = 0 ] || { echo "Run this as root." >&2; exit 1; }

missing=()
for package in nginx certbot git python3 curl ca-certificates; do
  dpkg -s "$package" >/dev/null 2>&1 || missing+=("$package")
done
if [ ${#missing[@]} -gt 0 ]; then
  echo "Installing: ${missing[*]}"
  apt-get update -q
  apt-get install -y -q --no-install-recommends --no-upgrade "${missing[@]}"
fi

id rollama >/dev/null 2>&1 ||
  useradd --system --user-group --home-dir "$root" --no-create-home --shell /usr/sbin/nologin rollama

# The sticky bit lets the rollama user switch the `current` link, but not replace root's folders.
install -d -o root -g rollama -m 1775 "$root"
install -d -o rollama -g rollama -m 755 "$root/releases" "$root/shared"
install -d -o root -g root -m 755 "$root/bin" "$root/acme"
install -o root -g root -m 755 release.py rollback.sh "$root/bin/"
install -o root -g root -m 644 rollama-site.service rollama-site.timer /etc/systemd/system/
systemctl daemon-reload

# Put a version of our nginx site in place. If nginx rejects it, put back what was there.
use_site() {
  local before was_on=yes
  [ -e "$enabled" ] || was_on=no
  before=$(mktemp)
  [ ! -f "$site" ] || cp "$site" "$before"
  cat > "$site.new"
  if cmp -s "$site.new" "$site" && [ -e "$enabled" ]; then rm "$site.new" "$before"; return; fi
  mv "$site.new" "$site"
  ln -sfn "$site" "$enabled"
  if ! nginx -t; then
    if [ -s "$before" ]; then cp "$before" "$site"; else rm -f "$site"; fi
    [ "$was_on" = yes ] || rm -f "$enabled"
    rm "$before"
    echo "nginx rejected the new site, so nothing was changed." >&2
    exit 1
  fi
  rm "$before"
  systemctl reload nginx
}

nginx -t || { echo "nginx already has a broken configuration. Fix that first." >&2; exit 1; }
backup=/root/nginx-before-rollama.tar.gz
[ -f "$backup" ] || (umask 077 && tar -czf "$backup.new" -C /etc nginx && mv "$backup.new" "$backup")

# Build the site first, so that it is ready when nginx starts to answer.
systemctl start rollama-site.service
systemctl enable --now rollama-site.timer

if [ ! -e "/etc/letsencrypt/live/$domain/fullchain.pem" ]; then
  sed -e '/^# HTTPS/,$d' -e "s/DOMAIN/$domain/g" nginx.conf | use_site
  account=(--register-unsafely-without-email)
  [ -z "${ROLLAMA_ACME_EMAIL:-}" ] || account=(--email "$ROLLAMA_ACME_EMAIL")
  request=(certbot certonly --webroot -w "$root/acme" -d "$domain"
    --non-interactive --agree-tos "${account[@]}" --deploy-hook "systemctl reload nginx")
  "${request[@]}" --dry-run # the test environment first: failures there don't count
  "${request[@]}"
fi
sed "s/DOMAIN/$domain/g" nginx.conf | use_site

live=$(curl -fsS --max-time 20 "https://$domain/build.json") ||
  { echo "Everything is installed, but https://$domain does not answer yet." >&2; exit 1; }
echo "Done. https://$domain is live: $live"
