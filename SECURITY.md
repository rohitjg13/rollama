# Security

**A robot skill by someone else is a program that runs with your permissions.** ropaca can't make it safe. [SAFETY.md](SAFETY.md) says what
ropaca checks and what it doesn't.

## Report a problem

- **A shared robot skill that does harm:** [use this form](https://github.com/rohitjg13/ropaca/issues/new?template=harmful-skill.yml). Everyone can read it. That is fine,
  because others should stop using the skill.
- **A hole in ropaca itself**, such as a way to run code without being asked, or to move an arm past its limits:
  [tell us in private](https://github.com/rohitjg13/ropaca/security/advisories/new). You need an account on GitHub for that.

Only the newest version gets corrections. ropaca is made by volunteers in their free time, so we can't promise how fast.

## What counts

- A shared robot skill that is installed although its files aren't those in the list, or although its version was revoked
- Code that runs while something is only checked, searched for or installed
- Something on another computer or a web page that can move your arm
- A movement that gets past the limits of the arm, or a stop that doesn't stop it

A robot skill that you have agreed to and that then does harm isn't a hole in ropaca. Report that skill instead.
