<!-- A picture that moves, from static/NAME.webp, and static/NAME-still.webp for people who don't want that.
The button needs static/page.js. -->
<script lang="ts">
  const { name, alt, caption, height = 600, lazy = false }:
    { name: string; alt: string; caption: string; height?: number; lazy?: boolean } = $props();
</script>

<!-- svelte-ignore a11y_figcaption_index (the button below belongs to the clip) -->
<figure class="clip">
  <picture>
    <source srcset="/{name}-still.webp" media="(prefers-reduced-motion: reduce)">
    <img src="/{name}.webp" width="960" {height} {alt} loading={lazy ? "lazy" : undefined}>
  </picture>
  <figcaption>{caption}</figcaption>
  <p class="action" hidden><button type="button" class="motion">Stop the clip</button></p>
</figure>
