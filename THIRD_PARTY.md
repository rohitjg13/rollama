# Third-party material

ropaca is licensed under [Apache-2.0](LICENSE). This page lists every robot model, mesh, font, dataset,
program and set of weights in this repository that comes from someone else, with its source, exact revision,
licence and what we changed.

None of these projects endorses ropaca.

## SO-101

- **Files:** [`profiles/so101`](profiles/so101), except `profile.yaml`, which was made for ropaca
- **Source:** MuJoCo Menagerie, folder
  [`robotstudio_so101`](https://github.com/google-deepmind/mujoco_menagerie/tree/0b8773ab17a2472e819ac366cd9f73d4df352435/robotstudio_so101)
- **Revision:** `0b8773ab17a2472e819ac366cd9f73d4df352435`
- **Original design:** The Robot Studio,
  [SO-ARM100](https://github.com/TheRobotStudio/SO-ARM100/tree/aec17bbc256d1a7342d53aaa4950595d4c30b40d)
- **Credit:** Rob Knight and the other SO-ARM100 authors, and the MuJoCo Menagerie contributors
- **Licence:** Apache-2.0. Its text is in [`profiles/so101/LICENSE`](profiles/so101/LICENSE). Neither project
  names a copyright owner in it.
- **Our changes:** In `so101.xml`, a box and two discs stand for each of the six servos. We left out the two
  servo meshes, `sts3215_03a_v1.stl` and `sts3215_03a_no_horn_v1.stl`, because we couldn't confirm who owns
  them, and one mesh that nothing used. Masses, joints and collision shapes are the same.

## WidowX 250 S

- **Files:** [`profiles/wx250s`](profiles/wx250s), except `profile.yaml`, which was made for ropaca
- **Source:** MuJoCo Menagerie, folder
  [`trossen_wx250s`](https://github.com/google-deepmind/mujoco_menagerie/tree/0b8773ab17a2472e819ac366cd9f73d4df352435/trossen_wx250s)
- **Revision:** `0b8773ab17a2472e819ac366cd9f73d4df352435`
- **Original design:** Trossen Robotics,
  [interbotix_ros_manipulators](https://github.com/Interbotix/interbotix_ros_manipulators)
- **Credit:** Trossen Robotics and the MuJoCo Menagerie contributors
- **Licence:** BSD-3-Clause, copyright 2023 Trossen Robotics. Its text is in
  [`profiles/wx250s/LICENSE`](profiles/wx250s/LICENSE).
- **Our changes:** None

## Franka Panda

- **Files:** [`profiles/panda`](profiles/panda), except `profile.yaml`, which was made for ropaca
- **Source:** MuJoCo Menagerie, folder
  [`franka_emika_panda`](https://github.com/google-deepmind/mujoco_menagerie/tree/0b8773ab17a2472e819ac366cd9f73d4df352435/franka_emika_panda)
- **Revision:** `0b8773ab17a2472e819ac366cd9f73d4df352435`
- **Original design:** Franka Robotics, [franka_ros](https://github.com/frankarobotics/franka_ros)
- **Credit:** Franka Robotics GmbH and the MuJoCo Menagerie contributors
- **Licence:** Apache-2.0, copyright 2023 Franka Robotics GmbH. Its text is in
  [`profiles/panda/LICENSE`](profiles/panda/LICENSE), and the notice of franka_ros in
  [`profiles/panda/NOTICE`](profiles/panda/NOTICE).
- **Our changes:** We left out the detailed meshes that are only for looks. The simpler meshes that the arm
  collides with are shown instead. Masses, joints and collision shapes are the same.

## Koch low-cost arm

- **Files:** [`profiles/koch`](profiles/koch), except `profile.yaml`, which was made for ropaca
- **Source:** MuJoCo Menagerie, folder
  [`low_cost_robot_arm`](https://github.com/google-deepmind/mujoco_menagerie/tree/0b8773ab17a2472e819ac366cd9f73d4df352435/low_cost_robot_arm)
- **Revision:** `0b8773ab17a2472e819ac366cd9f73d4df352435`
- **Original design:** Alexander Koch,
  [low_cost_robot](https://github.com/AlexanderKoch-Koch/low_cost_robot), and version 1.1 of it,
  [koch-v1-1](https://github.com/jess-moss/koch-v1-1)
- **Credit:** Alexander Koch, Jess Moss, the Hugging Face team and the MuJoCo Menagerie contributors
- **Licence:** Apache-2.0 for the model and for version 1.1. Its text is in
  [`profiles/koch/LICENSE`](profiles/koch/LICENSE). MIT, copyright 2024 Alexander Koch, for the original
  arm. Its text is in [`profiles/koch/LICENSE.low_cost_robot`](profiles/koch/LICENSE.low_cost_robot).
- **Our changes:** The detailed meshes of the servos are left out, because we found no permission from their maker
  to pass them on. Plain boxes and discs, measured on those meshes, stand in for them. The base has its
  inertia written down, because it came from those meshes too. Contact between the base and the upper arm is
  switched off. They come close but never touch. Masses, joints and collision shapes are the same.

## Kinova Gen3 lite

- **Files:** [`profiles/gen3lite`](profiles/gen3lite), except `profile.yaml`, which was made for ropaca
- **Source:** Kinova's own ROS 2 packages, folder
  [`kortex_description`](https://github.com/Kinovarobotics/ros2_kortex/tree/b2aa46b29ae8fadd5b293c57e3500925c61eb8e8/kortex_description)
- **Revision:** `b2aa46b29ae8fadd5b293c57e3500925c61eb8e8`
- **Credit:** Kinova inc. and the contributors to ros2_kortex
- **Licence:** BSD-3-Clause, copyright 2018 Kinova inc. Its text is in
  [`profiles/gen3lite/LICENSE`](profiles/gen3lite/LICENSE).
- **Our changes:** The meshes have fewer triangles, so that they take up half the space. No corner moved by more
  than 1.5 mm. In the URDF file, we added where the meshes are and left out the settings for a real
  arm's network address and login. Links, joints, limits and masses are the same.

## ReactorX-200

- **Files:** [`profiles/rx200`](profiles/rx200), except `profile.yaml`, which was made for ropaca
- **Source:** Trossen Robotics' own ROS packages, folder
  [`interbotix_xsarm_descriptions`](https://github.com/Interbotix/interbotix_ros_manipulators/tree/0bb2b0e6d0e619bff02cf74dbd5af5681dcf80c9/interbotix_ros_xsarms/interbotix_xsarm_descriptions)
- **Revision:** `0bb2b0e6d0e619bff02cf74dbd5af5681dcf80c9`
- **Credit:** Trossen Robotics and the contributors to interbotix_ros_manipulators
- **Licence:** BSD-3-Clause, copyright 2023 Trossen Robotics. Its text is in
  [`profiles/rx200/LICENSE`](profiles/rx200/LICENSE).
- **Our changes:** We made one URDF file from the maker's templates and added where the meshes are. The small
  propeller on the gripper's motor doesn't turn, the arm is plain grey, and settings that only ROS reads are
  left out. Links, limits, masses and the other joints are the same.

## UFACTORY xArm 7

- **Files:** [`profiles/xarm7`](profiles/xarm7), except `profile.yaml`, which was made for ropaca
- **Source:** MuJoCo Menagerie, folder
  [`ufactory_xarm7`](https://github.com/google-deepmind/mujoco_menagerie/tree/0b8773ab17a2472e819ac366cd9f73d4df352435/ufactory_xarm7)
- **Revision:** `0b8773ab17a2472e819ac366cd9f73d4df352435`
- **Original design:** UFACTORY, [xarm_ros](https://github.com/xArm-Developer/xarm_ros)
- **Credit:** UFACTORY and the MuJoCo Menagerie contributors
- **Licence:** BSD-3-Clause, copyright 2018 UFACTORY Inc. Its text is in
  [`profiles/xarm7/LICENSE`](profiles/xarm7/LICENSE).
- **Our changes:** In `xarm7.xml`, all parts of the two fingers follow one joint, one to one. The original closes
  their linkages in another way, which ropaca can't follow, and which comes to the same movement. Meshes, masses,
  limits and collision shapes are the same.

## ViperX 300 S

- **Files:** [`profiles/vx300s`](profiles/vx300s), except `profile.yaml`, which was made for ropaca
- **Source:** MuJoCo Menagerie, folder
  [`trossen_vx300s`](https://github.com/google-deepmind/mujoco_menagerie/tree/0b8773ab17a2472e819ac366cd9f73d4df352435/trossen_vx300s)
- **Revision:** `0b8773ab17a2472e819ac366cd9f73d4df352435`
- **Original design:** Trossen Robotics,
  [interbotix_ros_manipulators](https://github.com/Interbotix/interbotix_ros_manipulators)
- **Credit:** Trossen Robotics and the MuJoCo Menagerie contributors
- **Licence:** BSD-3-Clause, copyright 2023 Trossen Robotics. Its text is in
  [`profiles/vx300s/LICENSE`](profiles/vx300s/LICENSE).
- **Our changes:** None

## ARX L5

- **Files:** [`profiles/arx-l5`](profiles/arx-l5), except `profile.yaml`, which was made for ropaca
- **Source:** MuJoCo Menagerie, folder
  [`arx_l5`](https://github.com/google-deepmind/mujoco_menagerie/tree/0b8773ab17a2472e819ac366cd9f73d4df352435/arx_l5)
- **Revision:** `0b8773ab17a2472e819ac366cd9f73d4df352435`
- **Original design:** ARX, [ARX_Model](https://github.com/ARXroboticsX/ARX_Model)
- **Credit:** ARXrobotics, Jonathan Zamora and the MuJoCo Menagerie contributors
- **Licence:** BSD-3-Clause, copyright 2023-2025 ARXrobotics. Its text is in
  [`profiles/arx-l5/LICENSE`](profiles/arx-l5/LICENSE).
- **Our changes:** The meshes are STL files instead of OBJ files, with the same triangles, because that takes a third
  of the space. The camera on the hand is left out, because we couldn't confirm who owns its mesh. Masses, joints and
  all other collision shapes are the same.

## Parts of the firmware

- **Files:** [`src/ropaca/firmware/esp32.bin`](src/ropaca/firmware/esp32.bin), the program that `ropaca flash` puts on
  an ESP32. Our own part of it is in [`firmware`](firmware).
- **Source:** [ESP-IDF](https://github.com/espressif/esp-idf/tree/v6.1.1) 6.1.1 with the FreeRTOS kernel, Mbed TLS and the
  TLSF memory allocator, and [Picolibc](https://github.com/picolibc/picolibc) from Espressif's compiler, version
  15.2.0_20251204
- **Credit:** Espressif Systems, Amazon.com, Cadence Design Systems, Keith Packard and the authors of Newlib, and everybody
  named in the file below
- **Licence:** Apache-2.0, MIT, BSD-2-Clause, BSD-3-Clause and similar short ones. All notices are in
  [`LICENSE-esp32.txt`](src/ropaca/firmware/LICENSE-esp32.txt). The compiler added small parts of libgcc and libstdc++, under
  the GCC Runtime Library Exception.
- **Our changes:** None. We only chose [settings](firmware/sdkconfig.defaults).

The tool that puts it on a board, Espressif's [esptool](https://github.com/espressif/esptool), is under GPL-2.0-or-later. It
isn't in this repository. If you ask for `ropaca[flash]`, your installer gets it, and ropaca starts it as a program of its own.

Python packages that ropaca depends on aren't listed. They aren't part of ropaca, and your installer
downloads them from their own publishers.
