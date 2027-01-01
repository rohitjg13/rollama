// The buttons that copy commands and stop clips. Without JavaScript they stay hidden, and nothing else is missing.
"use strict";

for (const button of document.querySelectorAll(".copy")) {
  const commands = button.parentElement.previousElementSibling;
  const copied = button.nextElementSibling;
  button.addEventListener("click", async () => {
    try {
      await navigator.clipboard.writeText(`${commands.textContent}\n`);
      copied.textContent = "Copied";
    } catch {
      getSelection().selectAllChildren(commands);
      copied.textContent = "Your browser didn\u2019t allow it. The text is selected, so you can copy it yourself.";
    }
    setTimeout(() => { copied.textContent = ""; }, 6000);
  });
  button.parentElement.hidden = false;
}

for (const button of document.querySelectorAll(".motion")) {
  const picture = button.closest("figure").querySelector("picture");
  const image = picture.querySelector("img");
  const still = picture.querySelector("source").srcset;
  const clip = image.getAttribute("src");
  let moves = !matchMedia("(prefers-reduced-motion: reduce)").matches;
  const name = () => { button.textContent = moves ? "Stop the clip" : "Play the clip"; };

  button.addEventListener("click", () => {
    moves = !moves;
    picture.querySelector("source")?.remove(); // from now on the button decides
    image.src = moves ? clip : still;
    name();
  });
  name();
  button.parentElement.hidden = false;
}

// One film at a time. Without JavaScript all of them are there, below each other.
for (const choice of document.querySelectorAll(".choose")) {
  const buttons = [...choice.querySelectorAll("button")];
  const show = (chosen) => {
    for (const button of buttons) {
      button.setAttribute("aria-pressed", button === chosen);
      document.getElementById(button.getAttribute("aria-controls")).hidden = button !== chosen;
    }
  };
  for (const button of buttons) button.addEventListener("click", () => show(button));
  show(buttons[0]);
  choice.hidden = false;
}
