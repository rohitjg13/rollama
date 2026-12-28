import { groups } from "#lib/guides.ts";
import { titleOf } from "#lib/markdown.ts";

export const load = () => ({
  groups: groups.map(({ name, guides }) => ({
    name,
    guides: guides.map(({ slug, file, summary }) => ({ slug, summary, title: titleOf(file) })),
  })),
});
