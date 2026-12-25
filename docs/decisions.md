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

**Scenes are data.** A skill's `scene.py` runs in the worker and returns a list of objects. Building
the simulation directly would put a stranger's code inside the trusted process.
