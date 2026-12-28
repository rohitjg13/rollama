<script lang="ts">
  import type { Snippet } from "svelte";
  import { page } from "$app/state";
  import "../style.css";

  const { children }: { children: Snippet } = $props();
  const path = $derived(page.url.pathname);
  const parts = [["Skills", "/skills/"], ["Arms", "/arms/"], ["Docs", "/docs/"]];
</script>

<a class="skip" href="#content">Skip to the content</a>
<header class="top">
  <p class="name"><img src="/icon.svg" width="36" height="36" alt=""> ropaca</p>
  <nav aria-label="Main">
    <a href="/" aria-current={path === "/" ? "page" : undefined}>Home</a>
    {#each parts as [name, start]}
      <a href={start} aria-current={path === start ? "page" : path.startsWith(start) ? "true" : undefined}>{name}</a>
    {/each}
    <a href="https://github.com/rohitjg13/ropaca">GitHub</a>
  </nav>
</header>

<main id="content" tabindex="-1">
  {@render children()}
</main>

<footer>
  <p>ropaca is in early development. It is open source under Apache-2.0, and
  <a href="https://github.com/rohitjg13/ropaca">its code is on GitHub</a>.</p>
</footer>
