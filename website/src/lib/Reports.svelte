<!-- What others say about one skill on one arm. -->
<script lang="ts">
  import { type Reported } from "#lib/listing.ts";

  const { reported }: { reported: Reported[] } = $props();
</script>

{#each reported as said}
  <span>Reported by {said.people === 1 ? "one person" : `${said.people} people`}, and not checked by us:
  {said.text} {said.simulated ? "in simulation" : "on a real arm"}.</span>
{/each}
