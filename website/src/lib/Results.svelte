<!-- What we know about one skill on one arm: what is missing, or how often it has worked. With `each`, every test on its own. -->
<script lang="ts">
  import { type Compared, type Fit } from "#lib/listing.ts";

  const { skill, fit, each = false }: { skill: Compared; fit: Fit; each?: boolean } = $props();
  const missing = $derived(fit.checks.filter((check) => !check.ok));
  const tests = $derived(fit.results.filter((result) => result.simulated).length);
</script>

{#if missing.length}
  {#each missing as check}<span>{check.name}: {check.text}</span>{/each}
{:else}
  {#if each && fit.results.length}
    {#each fit.results as result}
      <span>{result.simulated ? "Simulated" : "On a real arm"}{result.with ? `, ${result.with}` : ""}: {result.text}. {result.date}</span>
    {/each}
  {:else}<span>
    {#if !skill.simulated}Can’t be simulated.
    {:else if fit.simulation}Worked in simulation: {fit.simulation}{tests > 1 ? `, over ${tests} tests with different options` : ""}.
    {:else}No recorded test in simulation yet.{/if}
  </span>{/if}
  <span>{fit.real ? `Worked on real arms: ${fit.real}.` : "Untested on hardware."}</span>
  {#if each}{#each fit.reported ?? [] as said}
    <span>Reported by {said.people === 1 ? "one person" : `${said.people} people`}, and not checked by us:
    {said.text} {said.simulated ? "in simulation" : "on a real arm"}.</span>
  {/each}{/if}
{/if}
