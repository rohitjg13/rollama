// The two buttons in the header. Without JavaScript they stay hidden, and nothing else is missing.
"use strict";

const copy = document.querySelector("#copy");
const motion = document.querySelector("#motion");

copy.addEventListener("click", async () => {
  const commands = document.querySelector("#commands");
  const copied = document.querySelector("#copied");
  try {
    await navigator.clipboard.writeText(`${commands.textContent}\n`);
    copied.textContent = "Copied";
  } catch {
    getSelection().selectAllChildren(commands);
    copied.textContent = "Your browser didn\u2019t allow it. The commands are selected, so you can copy them yourself.";
  }
  setTimeout(() => { copied.textContent = ""; }, 6000);
});

const picture = document.querySelector(".clip picture");
const image = picture.querySelector("img");
let moves = !matchMedia("(prefers-reduced-motion: reduce)").matches;
const name = () => { motion.textContent = moves ? "Stop the clip" : "Play the clip"; };

motion.addEventListener("click", () => {
  moves = !moves;
  picture.querySelector("source")?.remove(); // from now on the button decides
  image.src = moves ? "/pick-cube.webp" : "/pick-cube-still.webp";
  name();
});
name();

for (const button of [copy, motion]) button.parentElement.hidden = false;
