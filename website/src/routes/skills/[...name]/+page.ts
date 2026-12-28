import { error } from "@sveltejs/kit";
import { builtIn, shared } from "#lib/listing.ts";

export const entries = () => [...builtIn, ...shared].map(({ name }) => ({ name }));

export function load({ params }) {
  const wanted = params.name.replace(/\/$/, ""); // SvelteKit counts the last slash as part of it
  const ours = builtIn.find(({ name }) => name === wanted);
  const theirs = shared.find(({ name }) => name === wanted);
  if (!ours && !theirs) error(404, "There is no such robot skill");
  return { ours, theirs };
}
