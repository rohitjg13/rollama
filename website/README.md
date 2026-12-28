# Website

The pages of <https://ropaca.rohitjg.com>, made with SvelteKit and finished at build time. How they get to the server is in
[deploy](../deploy/README.md).

You need Node 22.17 or later. In this folder:

```bash
npm ci --ignore-scripts
npm run dev            # shows the pages while you edit them
npm run check          # types, and what Svelte warns about
bash build.sh /tmp/site && python3 ../scripts/check_website.py /tmp/site
```

The last line needs Python 3.12 or later. It builds the site as the server does, then checks every link and that nothing breaks the server's rules.

- **The guides** are the Markdown files of this repository. `src/lib/guides.ts` lists the ones that have a page. A link to
  any other file goes to GitHub.
- **No inline scripts or styles.** The server's content security policy blocks them, and nothing may come from another
  address. Scripts are plain files in `static/`, and each page has to work without them.
- **The number on the start page** has to be the recorded one. `tests/test_readme.py` checks it.
- **Few packages:** SvelteKit with its static adapter, Svelte with its plugin for Vite, Vite, and `marked` for the Markdown. Their versions
  are exact. `svelte-check` and TypeScript are only for the type check.
