# Decisions

Choices that someone might reasonably question later, newest last.

**The server pulls the website.** GitHub holds no key to the server, so a leaked repository secret
can't reach it. The cost is a delay of up to five minutes.

**The website's nginx file doesn't turn on HTTP/2.** Before nginx 1.25 that option applies to every
site sharing the port, and the server has others.

**JSON between the runtime and the worker.** Messages are small and few, about ten a second, so a
faster format would buy nothing. JSON is easy to read in a log and can't run code when it is loaded.

**The worker's own pipes, not a socket.** There is no address for another program to connect to, no
socket file to leave behind, and both sides notice at once when the other one dies.

**A skill asks for a `two_finger` gripper.** Some arms slide both fingers together. Others, such as the
SO-101, swing one towards the other. Most skills work with either, so that is the default, and
`parallel` or `pivot` is for the few that depend on the movement.

**A profile corrects the model file with two offsets.** Model files put their origin and tool point
wherever their author liked. `base_offset` and `tool_offset` move them to rollama's frames, so the file
itself stays untouched and can be updated.

**Only learned skills state an `action`.** A coded skill's commands, such as `move_to`, already say what
they mean. A policy's numbers don't, so its manifest also states its joints, in order, and their units.
The policy file holds neither, and without them a policy for one arm would run on another.

**Scenes are data.** A skill's `scene.py` runs in the worker and returns a list of objects. Building
the simulation directly would put a stranger's code inside the trusted process.
