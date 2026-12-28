<!-- One robot skill next to every built-in arm. -->
<script lang="ts">
  import { titleOfArm, VERDICTS, type Compared } from "#lib/listing.ts";
  import MyArm from "#lib/MyArm.svelte";
  import Results from "#lib/Results.svelte";

  const { name, skill }: { name: string; skill: Compared } = $props();
</script>

<svelte:head><script src="/arms.js" defer></script></svelte:head>

<h2>On each arm</h2>
<p><code>ropaca check {name}</code> says the same about your own arm, and counts your own tests.</p>
<MyArm />
<ul class="today ranked">
  {#each skill.fits as fit}
    <li>
      <h3><a href="/arms/{fit.arm}/">{titleOfArm(fit.arm)}</a></h3>
      <p class="mine" data-arm={fit.arm} data-rank="9" hidden>My arm</p>
      <p class="fit"><b class={{ no: fit.level === "not compatible" }}>{VERDICTS[fit.level]}</b> <Results {skill} {fit} each /></p>
      <details>
        <summary>What we compared</summary>
        <ul class="plain">{#each fit.checks as check}<li>{check.ok ? "Fine" : "Missing"}: {check.name} {check.text}</li>{/each}</ul>
      </details>
    </li>
  {/each}
</ul>
