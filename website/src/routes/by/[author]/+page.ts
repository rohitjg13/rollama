import { error } from "@sveltejs/kit";
import { authors, shared } from "#lib/listing.ts";

export const entries = () => authors.map((author) => ({ author }));

export function load({ params }) {
  const skills = shared.filter(({ author }) => author === params.author);
  if (!skills.length) error(404, "There is nobody with that name");
  return { skills };
}
