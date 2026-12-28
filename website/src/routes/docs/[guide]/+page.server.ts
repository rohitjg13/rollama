import { error } from "@sveltejs/kit";
import { guides } from "#lib/guides.ts";
import { GITHUB, render } from "#lib/markdown.ts";

export const entries = () => guides.map(({ slug }) => ({ guide: slug }));

export function load({ params }) {
  const guide = guides.find(({ slug }) => slug === params.guide);
  if (!guide) error(404, "There is no such guide");
  return { ...render(guide.file), summary: guide.summary, source: GITHUB + guide.file };
}
