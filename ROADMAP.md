# Roadmap

What comes next, in this order. There are no dates, because each step has to work before the next one
starts. The [README](README.md) says what works today.

1. **Done: a simulated arm that picks up a cube** and finds it in camera images, with its success rate
   published.
2. **Done: very different arms, in simulation.** The robot skill that picks up a cube works on eight of them
   without a single change. This decided whether the main idea holds.
3. **The SO-101 as a real arm.** Setup, calibration, manual control and a way to stop it from anywhere are
   written, and **untested on hardware**. What is missing is someone who goes through the
   [checklist](docs/hardware-checklist-so101.md) with a real one.
4. **Homemade arms.** Ordinary hobby servos, a small ESP32 board, and a setup that asks you which part just moved and
   draws the arm from a few lengths. It is written, and **untested on hardware**. Here too, someone has to go through the
   [checklist](docs/hardware-checklist-homemade.md) with a real one.
5. **A bridge to ROS 2**, for those who want it. An arm that already runs in ROS can run ropaca's robot skills, and
   MoveIt can drive an arm that you built with ropaca. It is written, and **untested on hardware**. It is a
   [separate package](ros/README.md), and ropaca itself doesn't need ROS.
6. **Learned robot skills.** Neural networks trained with [LeRobot](https://github.com/huggingface/lerobot),
   including [recording your own examples and fine-tuning](docs/learned-skills.md). The commands are written, and
   **untested on hardware**. [One network](skills/pick-red-cube/README.md) picks up a cube with eight simulated arms, and [another](skills/put-red-cube/README.md) puts it into an area. What is missing is one that has learned from a real arm.
7. **Sharing.** Finding, installing and publishing robot skills, and sharing how often they worked on your
   arm. [All of it is written](docs/share-a-skill.md), and the list has [its first robot skill](https://github.com/rohitjg13/traffic-light), which is one of ours.
   What is missing is a first one by someone else, and the first results that someone sends.
8. **A website** to browse robot skills and arms, more built-in robot skills, and version 1.0. The pages are written, and show the
   built-in ones.

## Not planned

- Factory arms. Their makers have good software, and safety rules that this project can't meet.
- Mobile robots, drones and legged robots, for now. They may come later, but first one arm on a table has to
  work well.
- Training large models.

Want something that isn't here, or want to help with something that is?
[Open an issue](https://github.com/rohitjg13/ropaca/issues).
