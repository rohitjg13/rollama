# ropaca's bridge to ROS 2

**Not ready yet.** So far there is only what the two sides say to each other, and nothing that uses it.

ropaca doesn't need ROS and never imports it. The bridge is a node of its own that runs in ROS's Python, and imports nothing from
ropaca. They talk over a socket on the same computer. There are two packages, because ROS makes action types only from CMake
packages:

- `ropaca_ros`, the bridge
- `ropaca_ros_interfaces`, the action `RunSkill`

Both are for ROS 2 Jazzy and Lyrical, and CI builds and tests them in the official containers.

## Who calls whom

The bridge listens on `127.0.0.1`, and ropaca connects to it. The bridge writes the port and a key into `bridge.json` in ropaca's data
folder, which only the same user can read. If the connection ends, the bridge stops what it was doing.

## A message

One line of JSON. `kind` says what it is. A message with a `number` gets an answer with the same number: either the one below, or
`refused` with a `code` for programs and a sentence for people, `why`. Each side counts its own questions. Positions are in radians,
or in metres for a joint that slides. A message with an unknown kind, a missing field or one too many is a fault, and ends the
connection. [messages.json](messages.json) has an example of each kind, and wrong ones. Both sides are tested with them.

First, both say `hello`, with the version of this format (now 1). ropaca's has the key.

### ropaca moves an arm that runs in ROS

| From ropaca | | The answer |
|---|---|---|
| `look` | What is there? | `robot`: the URDF, the joints that say where they are, and the controllers |
| `read` | A file that the URDF names, from the byte `start` on. Only ROS knows where `package://` is | `piece`: a part of it in base64, and whether it is the last |
| `use` | Take these joints and controllers from now on | `done`. After that come `state` and `others`, again and again |
| `move` | The next step. See below | none |
| `stop` | Send nothing new to the arm | `done`, once the arm stands still |

`others` names the other nodes that can move the same arm. ropaca can't keep them from it, so it warns.

**A `move` always ends at rest.** ropaca sends one in every tick, 50 times a second. Its `path` has postures that are one `tick` apart. The
first is where the arm should be right now, the second is the next step, and the others are how it brakes if nothing follows. If ropaca
or the connection dies, the arm finishes braking and holds still.

The first posture is there because of ROS's trajectory controller. Without it, the controller begins each new trajectory where it
measured the arm (`interpolate_from_desired_state` is off unless someone has turned it on). A real arm is always a little behind, so
it would lose some speed 50 times a second.

### ROS moves an arm that belongs to ropaca

ropaca sends an `offer` first: the arm's name, URDF and joints, its robot skills, whether ROS may move it (`moves`), and whether its
positions are only `estimated`. The bridge says `done`, and `state` follows again and again.

| From the bridge | | The answers |
|---|---|---|
| `follow` | A whole trajectory. ropaca checks all of it before anything moves | `accepted` or `refused`, and `ended` once the arm stands still |
| `run` | A robot skill with its options | The same, with `progress` in between |
| `cancel` | Stop what has this number | `ended` for that number |
