// Draws each arm from its measurements and bends it to reach the cube. All lengths are centimetres.
"use strict";

const CUBE = 4;
const cm = (length) => `${length.toFixed(0)}\u00a0cm`;
const slider = document.querySelector("#distance");
const readout = document.querySelector("output");

const arms = [...document.querySelectorAll("figure")].map((figure) => {
  const [upper, fore] = figure.dataset.links.split(" ").map(Number);
  const shoulder = Number(figure.dataset.shoulder);
  const hand = Number(figure.dataset.hand);
  // The hand points straight down, so the wrist sits one hand-length above the cube.
  const wristY = CUBE / 2 + hand;
  const reach = Math.floor(Math.sqrt((upper + fore) ** 2 - (wristY - shoulder) ** 2));
  return { figure, upper, fore, shoulder, wristY, reach, svg: figure.querySelector("svg") };
});

function bend(arm, distance) {
  const x = Math.min(distance, arm.reach);
  const y = arm.wristY - arm.shoulder;
  const far = Math.hypot(x, y);
  const cosine = (arm.upper ** 2 + far ** 2 - arm.fore ** 2) / (2 * arm.upper * far);
  const lift = Math.atan2(y, x) + Math.acos(Math.min(1, cosine));
  return { x, elbowX: arm.upper * Math.cos(lift), elbowY: arm.shoulder + arm.upper * Math.sin(lift) };
}

function draw(distance) {
  readout.textContent = cm(distance);
  const answers = [];
  for (const arm of arms) {
    const { x, elbowX, elbowY } = bend(arm, distance);
    const works = distance <= arm.reach;
    const grip = works ? CUBE / 2 + 0.7 : CUBE / 2 + 1.6;
    const palm = CUBE + 1.8;
    const links = `M0 -2.2V${-arm.shoulder}L${elbowX} ${-elbowY}L${x} ${-arm.wristY}V${-palm - 1.6}`;
    const fingers = `M${x - grip} -1.2V${-palm}H${x + grip}V-1.2`;
    const joints = [[0, arm.shoulder], [elbowX, elbowY], [x, arm.wristY]];

    let grid = "";
    for (let at = -5; at <= 45; at += 5) grid += `<path class="grid" d="M${at} -33V0"/>`;
    for (let at = 5; at <= 30; at += 5) grid += `<path class="grid" d="M-6 ${-at}H46"/>`;
    for (let at = 0; at <= 40; at += 10) grid += `<text class="ruler" x="${at}" y="3.4">${at}</text>`;

    arm.svg.innerHTML = `${grid}
      <path class="table" d="M-6 0H46"/>
      <path class="outline" d="${links}"/><path class="link" d="${links}"/>
      <rect class="cube" x="${distance - CUBE / 2}" y="${-CUBE}" width="${CUBE}" height="${CUBE}"/>
      <path class="finger-outline" d="${fingers}"/><path class="finger" d="${fingers}"/>
      ${joints.map(([jx, jy]) => `<circle class="joint" cx="${jx}" cy="${-jy}" r=".8"/>`).join("")}`;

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

// One slow sweep on arrival shows that the cube moves. Touching the slider ends it.
const goal = Number(slider.value);
let sweeping = !matchMedia("(prefers-reduced-motion: reduce)").matches;
slider.addEventListener("input", () => { sweeping = false; draw(Number(slider.value)); });
if (sweeping) {
  const start = performance.now();
  const step = (now) => {
    if (!sweeping) return;
    const t = Math.min(1, Math.max(0, now - start) / 1800);
    const at = 12 + (goal - 12) * (1 - (1 - t) ** 3);
    slider.value = at;
    draw(at);
    if (t < 1) requestAnimationFrame(step); else sweeping = false;
  };
  requestAnimationFrame(step);
} else {
  draw(goal);
}
