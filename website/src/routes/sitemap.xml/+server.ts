import { guides } from "#lib/guides.ts";

export const prerender = true;

export function GET({ url }) {
  const pages = ["/", "/docs/", ...guides.map(({ slug }) => `/docs/${slug}/`)];
  const text = `<?xml version="1.0" encoding="UTF-8"?>
<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
${pages.map((page) => `  <url><loc>${url.origin}${page}</loc></url>`).join("\n")}
</urlset>
`;
  return new Response(text, { headers: { "Content-Type": "application/xml" } });
}
