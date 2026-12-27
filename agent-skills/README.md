# Agent skills

An **agent skill** teaches a coding agent something. A **robot skill** is what an arm runs. This folder has one of the first
kind, which makes the second kind.

## ropaca-skill-maker

Describe in plain words what a robot arm should do, and your coding agent writes the robot skill, tests it in simulation
and tells you how often it worked. You don't have to read or write any code. You do have to say yes twice: to the plan, and to
the scenes that it is tested in.

**It isn't finished,** and changes from day to day. Everything it does is simulated, and nothing it has made was tried on a real
arm.

To try it, copy the folder `ropaca-skill-maker` to where your coding agent looks for agent skills. Its documentation says
where that is. It has to support the open format from [agentskills.io](https://agentskills.io). Then tell it what you want:

> I'd like a robot arm to put my red cube on top of the blue one.

What ropaca itself makes sure of, whatever an agent does:

- It draws the scenes of a final test itself, and leaves out those that the robot skill has seen before.
- After you have agreed to the scenes and to what counts as a success, a change to either stops the final test.
- It lists every final test there was, not only the best one, and does at most three for each arm.

This prevents mistakes and shortcuts. It can't stop someone who wants to cheat on their own computer.
