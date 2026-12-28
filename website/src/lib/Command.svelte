<!-- Something to type in a terminal. The button needs static/page.js. -->
<script lang="ts">
  const { text, label, button = "Copy" }: { text: string; label: string; button?: string } = $props();
</script>

<!-- svelte-ignore a11y_no_noninteractive_tabindex (the keyboard must be able to scroll it on a phone) -->
<pre tabindex="0" aria-label={label}><code>{text}</code></pre>
<p class="action" hidden><button type="button" class="copy">{button}</button> <span role="status"></span></p>
