export const prerender = true;
// `/docs/wiring/` becomes `docs/wiring/index.html`, which nginx finds.
export const trailingSlash = "always";
// The pages are plain HTML. So SvelteKit adds no start script to them, which would be an inline one,
// and the server's content security policy forbids those. What a page needs is in static/*.js.
export const csr = false;
