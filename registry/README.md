# The list of shared robot skills

ropaca hosts no robot skills, only this list. Each one stays in its author's own repository on GitHub. **It has one
so far, and that is ours.** `ropaca publish` adds to it, with a pull request. [The guide](../docs/share-a-skill.md) says how.

## One file for each version

`skills/priya/fold-towel/1.0.0.yaml`:

```yaml
schema_version: 1
name: priya/fold-towel          # the author's GitHub name, in lower case, and the name in skill.yaml
version: 1.0.0
source: https://github.com/priya/fold-towel    # all of the repository is the skill's folder
commit: 0123456789abcdef0123456789abcdef01234567
sha256: 0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef
bytes: 48213                    # all files together, unpacked. At most 50 MB
publisher_id: 12345678          # GitHub's number for the account, which stays the same
manifest:                       # everything that is in skill.yaml
  schema_version: 1
  name: fold-towel
  version: 1.0.0
  description: Fold a towel
  license: Apache-2.0
  kind: coded
  sdk: ">=0.1,<0.2"
  tags: [cloth]
  requires:
    min_joints: 5
    gripper: {type: two_finger, min_opening_mm: 20}
  simulation: {supported: true, scene: scene.py}
  success: {check: completed, timeout_s: 60}
```

With `manifest`, `ropaca search --arm` and the website can say which arms a robot skill suits before anyone installs it. It has to be the
same as `skill.yaml`. A newer ropaca may allow fields there that an older one doesn't know. **Then only that robot skill needs a newer
ropaca**, and the rest of the list still works. So the list itself only asks this of it:

- It has `name`, `version`, `kind`, `description` and `license`, and maybe `tags`. The description and the license are one line of at most 200
  letters.
- It takes at most 16 kB as JSON, with at most 12 levels, no number beyond a billion and no invisible characters.

These rules can't get looser. An older ropaca would refuse the whole list.

A published version never changes. Its author can only add `withdrawn: <why>`. Then nobody gets it any more, and those who have it keep it.

`sha256` is made from the archive that GitHub has for that commit. It has to have the same files that GitHub's page shows, so a
`.gitattributes` can't leave out or change any of them. Take the SHA-256 of each file. For each one, in the order of their paths, compared folder by folder, write a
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

## Results

`results/pick-cube/0.2.0/so101-real/priya.yaml` has all tests that one person did with one version on one kind of arm. `ropaca submit` writes it
from the records of `ropaca test`:

```yaml
schema_version: 1
skill: pick-cube
version: 0.2.0
skill_hash: 0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef  # without the README
arm: so101
simulated: false
submitter: priya
submitter_id: 12345678
tests:
- began: 2026-12-28 09:30:00+00:00
  ropaca: 0.4.5
  profile_version: 1.0.0
  profile_hash: 0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef  # of the arm's profile and model
  params: {object: red cube, speed: 0.5}
  trials: 20                    # those that count
  successes: 17
  failures: {grasp_missed: 2, other: 1}
  invalid: 1                    # trials that don't count
  video: https://example.com/my-test
```

Anyone can call their arm `so101`, so `profile_hash` has to be the one of the profile that comes with ropaca. For an older version of that
profile, a maintainer compares it. A later pull request may add tests to the file, and never change or remove one. **These numbers are community reported.** People can change the
records on their computer, so they never make an arm Verified. They aren't in the index. The website shows them on the robot skill's page, marked as reported by others.

### With an arm of one's own

An arm that doesn't come with ropaca has the name of whoever described it in front, and a folder of its own. So its results can't be mistaken for those of
an arm that we have tested:

```
own-arms/priya/my-arm/1.0.0/profile/                              # profile.yaml, the model and the licence, as they were tested
own-arms/priya/my-arm/1.0.0/results/pick-cube/0.2.0-simulated.yaml
```

The file is like the one above, with `arm: priya/my-arm`. All its tests have the same `profile_hash`, and that is the hash of the files in `profile`, made like
the `sha256` of a robot skill, but without the licence. The files may take 5 MB together. They never change. A changed arm needs a higher
`profile_version`, and so a new folder. Only the person who described an arm can send results with it so far.

The website shows them below our own arms, under "On arms that others have described". They count nowhere else.

## The checks on a pull request

`scripts/check_registry.py` has the rules, and `.github/workflows/registry.yml` runs it. **WRONG** has to be corrected. **FOR A MAINTAINER** also
makes the check fail, because a person has to decide: the first contribution by someone, a name like another one, a neural
network, a new arm, a change to what belongs to someone else, or to any other file.

For the maintainer: look at the list of changed files first. If the pull request touches anything outside `registry/`, the checks themselves could have been
changed. Then merge by hand.

## The index

`uv run scripts/make_index.py` checks all of this and names skills that look like others. `uv run scripts/make_files.py` writes the
index, `index.json`, and compares the manifests with the built-in arms for the website. **Run it after merging a new version.** Until
then, the website says that we haven't compared it yet.

The index is one JSON file with the lists `skills` and `revoked`. The website publishes it, and ropaca downloads it from
https://ropaca.rohitjg.com/index/v1.json, or uses the address or path in `ROPACA_INDEX`. The formats: [entry](../docs/schemas/entry.schema.json),
[results](../docs/schemas/results.schema.json), [revoked](../docs/schemas/revoked.schema.json), [index](../docs/schemas/index.schema.json).
