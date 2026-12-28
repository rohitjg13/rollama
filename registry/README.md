# The list of shared robot skills

ropaca hosts no robot skills, only this list. Each one stays in its author's own repository on GitHub. **The list is empty
so far.** There is no command to add to it either. That comes later.

## One file for each version

`skills/priya/fold-towel/1.0.0.yaml`:

```yaml
schema_version: 1
name: priya/fold-towel          # the author's GitHub name, in lower case, and the name in skill.yaml
version: 1.0.0
kind: coded                     # this and the next three are the same as in skill.yaml
description: Fold a towel
tags: [cloth]
license: Apache-2.0
source: https://github.com/priya/fold-towel    # all of the repository is the skill's folder
commit: 0123456789abcdef0123456789abcdef01234567
sha256: 0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef
bytes: 48213                    # all files together, unpacked. At most 50 MB
publisher_id: 12345678          # GitHub's number for the account, which stays the same
```

A published version never changes. Its author can only add `withdrawn: <why>`. Then nobody gets it any more, and those who have it keep it.

`sha256` is made from the archive that GitHub has for that commit, because authors can leave files out of it with
`export-ignore`. Take the SHA-256 of each file. For each one, in the order of their paths, compared folder by folder, write a
line with the hash, a space and the path. The SHA-256 of all these lines is the hash. In the code, that is `combined` in
`src/ropaca/library.py`.

## Versions that do harm

`revoked.yaml` lists them, with a reason that people get to see. ropaca doesn't install them, and doesn't run them
where they are installed. Without `versions`, all of them are meant, also those still to come.

```yaml
schema_version: 1
revoked:
  - name: mallory/steal
    versions: [1.0.0]
    reason: It sends your files to someone else.
```

## The index

`uv run scripts/make_index.py` checks all of this and names skills that look like others. `uv run scripts/make_files.py` writes the index, `index.json`:
one JSON file with the lists `skills` and `revoked`. The website publishes it, and ropaca downloads it from
https://ropaca.rohitjg.com/index/v1.json, or uses the address or path in `ROPACA_INDEX`. The formats: [entry](../docs/schemas/entry.schema.json),
[revoked](../docs/schemas/revoked.schema.json), [index](../docs/schemas/index.schema.json).
