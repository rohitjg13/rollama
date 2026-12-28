import adapter from "@sveltejs/adapter-static";
import { sveltekit } from "@sveltejs/kit/vite";
import { defineConfig } from "vite";

/**
 * Nobody has a page under /by/ as long as nobody shares a robot skill.
 * @param {{ routes: string[], message: string }} unseen
 */
function handleUnseenRoutes({ routes, message }) {
  if (routes.some((route) => route !== "/by/[author]")) throw new Error(message);
}

export default defineConfig({
  plugins: [
    sveltekit({
      adapter: adapter(),
      // Not relative, because 404.html is shown at any address.
      paths: { origin: "https://ropaca.rohitjg.com", relative: false },
      prerender: { handleUnseenRoutes },
    }),
  ],
  // The server's content security policy allows no pictures inside a page's own text.
  build: { assetsInlineLimit: 0 },
  // The guides are the Markdown files of the repository, one folder up.
  server: { fs: { allow: [".."] } },
});
