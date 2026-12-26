# Roadmap

What comes next, in this order. There are no dates, because each step has to work before the next one
starts. The [README](README.md) says what works today.

1. **Done: a simulated arm that picks up a cube** and finds it in camera images, with its success rate
   published.
2. **A second, very different arm, in simulation.** This is next. The skill that picks up a cube has to work on it
   without a single change. This decides whether the main idea holds. If it doesn't, this page will say
   so.
3. **The SO-101 as a real arm.** Setup, calibration, manual control and a way to stop it from anywhere.
4. **Homemade arms.** Ordinary hobby servos, a small ESP32 board, and a setup that asks you which part
   just moved. You describe your arm in one file and write no driver.
5. **A bridge to ROS 2,** for those who want it. An arm that already runs in ROS can run ropaca's skills, and
   MoveIt can drive an arm that you built with ropaca. It will be a separate package. ropaca itself won't
   need ROS.
6. **Learned skills.** Neural networks trained with [LeRobot](https://github.com/huggingface/lerobot),
   including recording your own examples and fine-tuning.
7. **Sharing.** Finding, installing and publishing skills, and sharing how often they worked on your arm.
8. **A website** to browse skills and arms, more built-in skills, and version 1.0.

## Not planned

- Factory arms. Their makers have good software, and safety rules that this project can't meet.
- Mobile robots, drones and legged robots, for now. They may come later, but first one arm on a table has to
  work well.
- Training large models.

Want something that isn't here, or want to help with something that is?
[Open an issue](https://github.com/rohitjg13/ropaca/issues).
