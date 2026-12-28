// Remembers which arm is yours, marks what fits it, and filters the list of robot skills. Which skill fits is
// already in the page. Without JavaScript the whole list shows.
"use strict";

const KEY = "my-arm";
const get = (id) => document.getElementById(id);
const marks = [...document.querySelectorAll("[data-arm]")];
const lists = [...document.querySelectorAll(".ranked")].map((list) => ({ list, items: [...list.children] }));
const choice = get("my-arm");
const button = get("is-my-arm");
const filters = get("filters");
let arm = "";

// Some browsers forbid to remember anything. Then the choice lasts as long as the page.
function remember() {
  try {
    if (arm) localStorage.setItem(KEY, arm);
    else localStorage.removeItem(KEY);
  } catch {}
}
function recall() {
  try {
    arm = localStorage.getItem(KEY) ?? "";
  } catch {}
}

function show() {
  const known = marks.some((mark) => mark.dataset.arm === arm);
  for (const mark of marks) mark.hidden = mark.dataset.arm !== arm;
  for (const each of document.querySelectorAll("[data-any]")) each.hidden = known;
  if (choice) choice.value = known ? arm : "";
  if (button) button.setAttribute("aria-pressed", String(button.value === arm));

  // The rank is made by scripts/make_files.py. Shared skills that aren't compared
  // yet have none, and come after those that fit.
  for (const { list, items } of lists) {
    const rank = (item) => Number(item.querySelector("[data-arm]:not([hidden])")?.dataset.rank ?? 1);
    list.append(...items.toSorted((one, other) => rank(other) - rank(one)));
  }
  if (filters) filter(known);
}

function filter(known) {
  const words = get("search").value.toLowerCase().split(/\s+/);
  const only = get("only");
  only.parentElement.hidden = !known;
  let count = 0;
  const { items } = lists[0];
  for (const item of items) {
    const { words: text, tags, kind, from } = item.dataset;
    const mark = item.querySelector(".fit:not([hidden])");
    const fits = mark.dataset.arm && !mark.querySelector(".no");
    item.hidden = !(
      words.every((word) => text.includes(word))
      && (!get("tags").value || tags.split(" ").includes(get("tags").value))
      && [kind, ""].includes(get("kind")?.value ?? "")
      && [from, ""].includes(get("from")?.value ?? "")
      && (!known || !only.checked || fits)
    );
    if (!item.hidden) count += 1;
  }
  get("count").textContent = count ? `${count} of ${items.length} robot skills` : "No robot skill is like that.";
  get("nothing").hidden = count > 0;
}

choice?.addEventListener("change", () => {
  arm = choice.value;
  remember();
  show();
});
button?.addEventListener("click", () => {
  arm = button.value === arm ? "" : button.value;
  remember();
  show();
});
filters?.addEventListener("input", show);
get("nothing")?.firstElementChild.addEventListener("click", () => {
  for (const field of filters.querySelectorAll("input, select:not(#my-arm)")) field.value = "";
  get("only").checked = false;
  show();
  get("search").focus();
});

// Also when someone comes back to this page and has chosen another arm meanwhile.
addEventListener("pageshow", () => {
  recall();
  show();
});
for (const each of [choice, button]) if (each) each.parentElement.hidden = false;
if (filters) filters.hidden = false;
