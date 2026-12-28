import { error } from "@sveltejs/kit";
import { arms } from "#lib/listing.ts";

export const entries = () => arms.map(({ name }) => ({ arm: name }));

export function load({ params }) {
  const arm = arms.find(({ name }) => name === params.arm);
  if (!arm) error(404, "There is no such arm");
  return { arm };
}
