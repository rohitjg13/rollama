# Website server

The server pulls. GitHub has no key to it, and nothing here holds a secret.

Every five minutes a systemd timer asks GitHub for the newest commit on `main` that passed CI. If it
isn't live yet, the `rollama` user builds it in a temporary folder, checks it, and switches one link.
The last five releases are kept. Pull requests are never built.

## Set up or repair

Works on a new Debian server, and is safe to run again. The address comes from your environment or SSH
settings, never from this repository.

```bash
export ROLLAMA_DEPLOY_HOST=...   # an SSH host you can log in to as root
COPYFILE_DISABLE=1 tar -C deploy -cz . | ssh "$ROLLAMA_DEPLOY_HOST" \
  'd=$(mktemp -d) && tar -xz -C "$d" && bash "$d/setup.sh"; code=$?; rm -rf "$d"; exit $code'
```

`ROLLAMA_DOMAIN` changes the address, and `ROLLAMA_ACME_EMAIL` registers an email for certificate
warnings. Set them on the server side of the command.

## Go back to the previous release

```bash
ssh "$ROLLAMA_DEPLOY_HOST" /srv/rollama/bin/rollback.sh
```

The commit you rolled back from is written to `/srv/rollama/shared/skip`, so the timer won't put it
back. The next commit that passes CI goes live as usual.

## See what it is doing

```bash
curl https://rollama.rohitjg.com/build.json                              # the live commit
ssh "$ROLLAMA_DEPLOY_HOST" journalctl -u rollama-site --since today      # what the timer did
```

The `Site check` workflow fails, and GitHub emails the owner, if the site is down or out of date.
