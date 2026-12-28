# Website server

The server pulls. GitHub has no key to it, and nothing here holds a secret.

Every five minutes a systemd timer asks GitHub for the newest commit on `main` that passed CI. If it
isn't live yet, the `ropaca` user builds it in a temporary folder, checks it, and switches one link.
The last five releases are kept. Pull requests are never built.

The build is [website/build.sh](../website/build.sh). It downloads its tools from npm, in the versions
of the lock file and without running their install scripts, and removes them again. On a Mac with
Node 22.23 it took 15 seconds and at most 250 MB of memory. The server allows it 10 minutes, 512 MB and
half a processor.

## Set up or repair

Works on a new Debian server, and is safe to run again. The address comes from your environment or SSH
settings, never from this repository.

The server needs Node 22.17 or later, with npm, where every user finds it. `setup.sh` doesn't install it,
because Debian's own can be too old. It stops if Node is missing.

```bash
export ROPACA_DEPLOY_HOST=...   # an SSH host you can log in to as root
COPYFILE_DISABLE=1 tar -C deploy -cz . | ssh "$ROPACA_DEPLOY_HOST" \
  'd=$(mktemp -d) && tar -xz -C "$d" && bash "$d/setup.sh"; code=$?; rm -rf "$d"; exit $code'
```

`ROPACA_DOMAIN` changes the address, and `ROPACA_ACME_EMAIL` registers an email for certificate
warnings. Set them on the server side of the command.

## Go back to the previous release

```bash
ssh "$ROPACA_DEPLOY_HOST" /srv/ropaca/bin/rollback.sh
```

The commit you rolled back from is written to `/srv/ropaca/shared/skip`, so the timer won't put it
back. The next commit that passes CI goes live as usual. The list of robot skills that ropaca downloads doesn't go back,
because an older one could allow what has been revoked since. The pages about them do go back.

## See what it is doing

```bash
curl https://ropaca.rohitjg.com/build.json                              # the live commit
ssh "$ROPACA_DEPLOY_HOST" journalctl -u ropaca-site --since today      # what the timer did
```

The `Site check` workflow fails, and GitHub emails the owner, if the site is down or out of date.
