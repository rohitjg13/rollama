<script lang="ts">
  import BuiltIn from "./BuiltIn.svelte";
  import Shared from "./Shared.svelte";

  const { data } = $props();
</script>

<svelte:head><script src="/page.js" defer></script></svelte:head>

<div class="guides">
  {#if data.ours}<BuiltIn skill={data.ours} />{:else if data.theirs}<Shared skill={data.theirs} />{/if}
</div>
