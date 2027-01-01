// Draws arms from their measurements and bends them. All lengths are centimetres. The first two arms
// pick up a cube as the page is scrolled, and the other two reach for one that a slider moves.
"use strict";

const CUBE = 4;
const cm = (length) => `${length.toFixed(0)}\u00a0cm`;

const armsIn = (place) => [...document.querySelectorAll(`${place} figure`)].map((figure) => {
  const [upper, fore] = figure.dataset.links.split(" ").map(Number);
  const shoulder = Number(figure.dataset.shoulder);
  const hand = Number(figure.dataset.hand);
  // The hand points straight down, so the wrist sits one hand-length above what it holds.
  const reach = Math.floor(Math.sqrt((upper + fore) ** 2 - (CUBE / 2 + hand - shoulder) ** 2));
  return { figure, upper, fore, shoulder, hand, reach, svg: figure.querySelector("svg") };
});

let grid = "";
for (let at = -5; at <= 45; at += 5) grid += `<path class="grid" d="M${at} -33V0"/>`;
for (let at = 5; at <= 30; at += 5) grid += `<path class="grid" d="M-6 ${-at}H46"/>`;
for (let at = 0; at <= 40; at += 10) grid += `<text class="ruler" x="${at}" y="3.4">${at}</text>`;

/** The hand at x, this high above the table and with its fingers this far from its middle. */
function draw(arm, { x, up, grip, cube, behind = "", before = "" }) {
  const wrist = up + arm.hand;
  const y = wrist - arm.shoulder;
  const far = Math.hypot(x, y);
  const cosine = (arm.upper ** 2 + far ** 2 - arm.fore ** 2) / (2 * arm.upper * far);
  const lift = Math.atan2(y, x) + Math.acos(Math.min(1, cosine));
  const elbow = [arm.upper * Math.cos(lift), arm.shoulder + arm.upper * Math.sin(lift)];
  const fore = Math.atan2(wrist - elbow[1], x - elbow[0]);
  const palm = up + 3.8, tip = up - 0.8;
  const links = `M0 -2.2V${-arm.shoulder}L${elbow[0]} ${-elbow[1]}L${x} ${-wrist}V${-palm - 1.6}`;
  const fingers = `M${x - grip} ${-tip}V${-palm}H${x + grip}V${-tip}`;
  const joints = [[0, arm.shoulder], elbow, [x, wrist]];
  arm.svg.innerHTML = `${grid}${behind}
    <path class="table" d="M-6 0H46"/>
    <path class="outline" d="${links}"/><path class="link" d="${links}"/>
    <rect class="cube" x="${cube[0] - CUBE / 2}" y="${-cube[1] - CUBE}" width="${CUBE}" height="${CUBE}"/>
    <path class="finger-outline" d="${fingers}"/><path class="finger" d="${fingers}"/>
    ${joints.map(([jx, jy]) => `<circle class="joint" cx="${jx}" cy="${-jy}" r=".8"/>`).join("")}${
    typeof before === "function" ? before(joints, [lift, lift - fore, fore + Math.PI / 2]) : before}`;
}

// --- The slider ---

const slider = document.querySelector("#distance");
const readout = document.querySelector("output");
const sliding = armsIn(".try-reach");

function slide(distance) {
  readout.textContent = cm(distance);
  const answers = [];
  for (const arm of sliding) {
    const works = distance <= arm.reach;
    draw(arm, {
      x: Math.min(distance, arm.reach), up: CUBE / 2, grip: works ? CUBE / 2 + 0.7 : CUBE / 2 + 1.6, cube: [distance, 0],
    });
    arm.figure.querySelector("span").textContent = works
      ? `Can do it. The cube is at ${cm(distance)} and this arm reaches ${cm(arm.reach)}.`
      : `Can’t do it. The cube is at ${cm(distance)} and this arm stops at ${cm(arm.reach)}.`;
    const name = arm.figure.querySelector("b").textContent.toLowerCase();
    arm.svg.setAttribute("aria-label", works
      ? `Side view of a ${name} holding a cube ${cm(distance)} away`
      : `Side view of a ${name} stretching towards a cube ${cm(distance)} away and stopping short`);
    answers.push(`${name} ${works ? "can" : "can’t"} do it`);
  }
  slider.setAttribute("aria-valuetext", `${cm(distance)}: ${answers.join(", ")}`);
}

slider.closest("[hidden]").hidden = false;
slider.addEventListener("input", () => slide(Number(slider.value)));
slide(Number(slider.value));

// --- The story ---

const story = document.querySelector(".story");
const stage = story.querySelector(".stage");
const steps = [...story.querySelectorAll(".steps li")];
const telling = armsIn(".story");
const AT = 22; // where the cube is
const calm = matchMedia("(prefers-reduced-motion: reduce)");
const roomy = matchMedia("(min-height: 38rem)"); // or else the arms and the words don't fit together

/** From 0 to 1 while `now` goes from one time to another, gently at both ends. */
function between(now, from, to) {
  const part = Math.min(1, Math.max(0, (now - from) / (to - from)));
  return part * part * (3 - 2 * part);
}

/** `now` is the number of the step, and how much of it is over. */
function tell(now) {
  const step = Math.min(steps.length - 1, Math.floor(now));
  steps.forEach((each, number) => each.classList.toggle("now", number === step));
  const across = between(now, 3, 3.45), down = between(now, 3.45, 3.85);
  const close = between(now, 4, 4.2), lift = between(now, 4.2, 4.7);
  for (const arm of telling) {
    const x = 13 + (AT - 13) * across;
    const up = 16 + (10 - 16) * across + (CUBE / 2 - 10) * down + 8 * lift;
    let behind = "", before = "";
    if (step === 1) {
      const end = between(now, 1, 1.6) * Math.PI / 2, far = arm.upper + arm.fore;
      const arc = `M${far} ${-arm.shoulder}A${far} ${far} 0 0 0 ${far * Math.cos(end)} ${-arm.shoulder - far * Math.sin(end)}`;
      behind = `<path class="reach" d="${arc}"/>`;
      if (now > 1.35) before = `<path class="measure" d="M0 -1.2H${arm.reach}M${arm.reach} -2.4V0"/><text class="says" x="${arm.reach}" y="-6" text-anchor="middle">reaches ${cm(arm.reach)}</text>`;
    } else if (step === 2) {
      const seen = between(now, 2, 2.5);
      const ray = (side) => `M40 -29L${40 + (AT + side - 40) * seen} ${-29 + (29 - 2) * seen}`;
      behind = `<path class="ray" d="${ray(-2.8)}${ray(2.8)}"/>`;
      before = `<rect class="camera" x="38" y="-31.5" width="5" height="3.6" rx=".4"/><circle class="eye" cx="38.6" cy="-29.300" r="1.1"/>`
        + (now > 2.5 ? `<rect class="found" x="${AT - 3.2}" y="-5.2" width="6.4" height="5.800"/><text class="says" x="${AT + 4.2}" y="-1.6">red cube, ${cm(AT)}</text>` : "");
    } else if (step === 3) {
      before = (joints, angles) => joints.map(([jx, jy], number) =>
        `<text class="says" x="${jx + (number ? 1.8 : -1.5)}" y="${-jy - 1.800}"${number ? "" : ' text-anchor="end"'}>${Math.round(angles[number] * 180 / Math.PI)}°</text>`).join("");
    } else if (step === 4 && now > 4.7) {
      before = `<text class="says" x="${AT + 4.2}" y="-9.5">It worked.</text>`;
    }
    draw(arm, { x, up, grip: CUBE / 2 + 1.6 - 0.9 * close, cube: [AT, 8 * lift], behind, before });
  }
}

let waiting = false;
function look() {
  waiting = false;
  if (!story.classList.contains("live")) return tell(steps.length);
  const length = story.offsetHeight - stage.offsetHeight;
  const gone = Math.min(1, Math.max(0, -story.getBoundingClientRect().top / length)) * steps.length;
  tell(calm.matches ? Math.min(steps.length, Math.floor(gone) + 0.99) : gone);
}
const soon = () => { if (!waiting) { waiting = true; requestAnimationFrame(look); } };
const fit = () => { story.classList.toggle("live", roomy.matches); look(); };
addEventListener("scroll", soon, { passive: true });
addEventListener("resize", soon);
roomy.addEventListener("change", fit);
calm.addEventListener("change", look);
fit();
