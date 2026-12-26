# Third-party material

ropaca is licensed under [Apache-2.0](LICENSE). This page lists every robot model, mesh, font, dataset
and set of weights in this repository that comes from someone else, with its source, exact revision,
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

Python packages that ropaca depends on aren't listed. They aren't part of ropaca, and your installer
downloads them from their own publishers.
