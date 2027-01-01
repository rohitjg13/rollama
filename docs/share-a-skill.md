# Share a robot skill

Others can install your robot skill with `ropaca pull`. It stays in your own repository on GitHub. ropaca only has a list
that says where it is.

**All of this is new.** We have published one robot skill of our own with it, [`traffic-light`](https://github.com/rohitjg13/traffic-light),
and nobody else has yet. Neural networks, `ropaca withdraw` and `ropaca submit` have only been tried with programs that play GitHub and Hugging Face. If something goes wrong, please [tell us](https://github.com/rohitjg13/ropaca/issues).

## 1. Check it

```bash
ropaca skill validate ./fold-towel
```

This uploads nothing. It looks for what would keep others from using it, and says how to correct that:

- `skill.yaml` has no mistakes, and its license has a [known name](https://spdx.org/licenses).
- There is a `LICENSE` and a `README.md`. Say there what you have tested, and on which arm.
- Its code uses only Python, NumPy and its own files. ropaca doesn't install packages for a robot skill, so a lock file
  would do nothing, and is refused.
- There are no passwords, no keys and no paths such as `/Users/mia/robots`, which have your name in them. This finds the usual
  kinds, not all of them. So look at your files yourself too.
- It has no pickles, compiled Python modules or links, at most 1000 files and folders, and at most 50 MB.
- It works in one of five simulated scenes. That only shows that it runs. `ropaca test` counts how often it works.

An option without a `default` or `choices` is a problem, because nobody else can guess a value. If the check of success names
the option, as in `object: "{object}"`, ropaca tries a red cube.

## 2. Publish it

You need [GitHub's program `gh`](https://cli.github.com) and an account there. Sign in once with `gh auth login`. ropaca uses that login
and never sees or stores a password or token.

```bash
ropaca publish ./fold-towel
```

ropaca checks the folder again. Then it shows every file and where it goes, and asks. Only after a yes:

1. It makes the public repository `fold-towel` in your account, or adds a new commit to it. It refuses to touch a
   repository of that name that holds something else.
2. It downloads that commit from GitHub, as others will, and makes the hash from it.
3. It opens a pull request to ropaca's list, from a copy of ropaca's repository in your account.

The list gets a copy of your `skill.yaml`. So `ropaca search --arm` and the website can say which arms your robot skill suits. For that, its
description has to be one line, and all of it at most 16 kB as JSON.

The commits have your GitHub name and the address that GitHub makes for you, and not your own. **Take care: what was public once
can't be taken back.** Others may have copied it.

If something fails on the way, run the same command again. It goes on where it stopped. Do the same if the pull request can't be merged
because the list has changed meanwhile.

**If the folder is a Git repository already**, ropaca makes no commits in it. Push it to `fold-towel` in your account yourself, and
then publish.

**If it is a neural network**, its weights in `./weights` go to your account on Hugging Face, with [the program
`hf`](https://huggingface.co/docs/huggingface_hub/guides/cli). Sign in with `hf auth login`. The `skill.yaml` that goes online names that place, and yours stays as
it is. If `weights` names a model on Hugging Face already, nothing is uploaded there.

## 3. What happens then

Checks run on the pull request. They compare the hash, look for secrets again and run the robot skill in simulation. A person has to look at it if
it is your first contribution, if the name is like another one, or if it is a neural network. Nothing is merged by itself.

After that, everybody gets it with `ropaca pull your-name/fold-towel`. **None of this says that a robot skill is safe or that it
works on a real arm**, and ropaca tells people so before they install it.

## New versions

A published version never changes. Write a higher `version` in `skill.yaml`, and publish again.

If a version turns out to be bad, withdraw it. Then nobody gets it any more, and those who have it keep it:

```bash
ropaca withdraw your-name/fold-towel 1.0.0 "It tears thin towels."
```

If it does harm, [report it](../SAFETY.md#report-a-harmful-robot-skill), so that it also stops working where it is installed.

## Send your results

How often does a robot skill work on your arm? This sends what `ropaca test` has recorded, also for robot skills by others:

```bash
ropaca test pick-cube --object "red cube"
ropaca submit pick-cube --video https://example.com/my-test
```

- It sends **all** tests of this version on this kind of arm, also the bad ones. You can't type in any numbers.
- A real arm needs a video, and you have to upload that yourself. For simulated tests, use `--sim` and leave it out.
- ropaca shows you the whole file first. It has numbers, the options of the robot skill and your GitHub name, and never a
  picture from your camera.
- It only works with robot skills that others can get too. Tests from before ropaca 0.7.1 can't be sent, because they don't say
  exactly which arm it was.

**With an arm that you have described yourself**, it also sends the arm's profile and model, so that others can see what you tested. It
has your GitHub name in front, such as `priya/my-arm`, and is shown apart from the arms that come with ropaca. ropaca lists the files and
their licence before you agree. Send only what you may share, and give a changed copy of another arm a `model` name of its own. A person looks at
each new arm before it is listed.

Anyone could change the records on their own computer. So these results are called **community reported**, and they never make an arm
Verified. The website shows them on the robot skill's page, next to our own and marked as reported by others.
