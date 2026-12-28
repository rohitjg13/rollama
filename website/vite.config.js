import adapter from "@sveltejs/adapter-static";
import { sveltekit } from "@sveltejs/kit/vite";
import { defineConfig } from "vite";

export default defineConfig({
  plugins: [sveltekit({ adapter: adapter(), paths: { origin: "https://ropaca.rohitjg.com" } })],
  // The server's content security policy allows no pictures inside a page's own text.
  build: { assetsInlineLimit: 0 },
  // The guides are the Markdown files of the repository, one folder up.
  server: { fs: { allow: [".."] } },
});
