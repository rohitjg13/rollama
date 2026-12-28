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
- **Robot skills and arms** come from `src/lib/listing.json`. `uv run scripts/make_files.py` writes it from `skills/`, `profiles/`,
  `docs/results.json` and `registry/`, and a test fails if it is out of date. A new folder in `skills/` gets its page this way. Whether a
  skill fits an arm is decided there, by the code that `ropaca check` uses, because the server has no Python. The browser only
  picks what is already in the page. So a visitor's arm can only be a built-in one.
- **Shared robot skills** come from `registry/index.json` itself, so a new one gets its page with the next build. `make_files.py` compares them
  with the arms, by the `skill.yaml` that the index has. Until someone has run it again, the page says that we haven't compared
  that version yet. We have no results of shared ones, and the pages say that too.
- **The order for an arm:** what fits comes first, then the lower end of the range that the true success rate probably lies in, over all
  recorded tests of this version. Real tests count instead of simulated ones once there are 20.
- **Pictures:** `static/arms/NAME.webp` for an arm, `static/NAME.webp` and `static/NAME-still.webp` for a robot skill. Without them the page
  has none. `scripts/make_media.py` makes them, in simulation.
- **Texts by strangers** are never HTML: no `{@html}` outside of the guides, and links go through `https()`. To try it with a made-up list of
  hostile texts: `ROPACA_WEBSITE=1 uv run pytest tests/test_website.py`.
- **No inline scripts or styles.** The server's content security policy blocks them, and nothing may come from another
  address. Scripts are plain files in `static/`, and each page has to work without them.
- **The number on the start page** has to be the recorded one. `tests/test_readme.py` checks it.
- **Few packages:** SvelteKit with its static adapter, Svelte with its plugin for Vite, Vite, and `marked` for the Markdown. Their versions
  are exact. `svelte-check` and TypeScript are only for the type check.
