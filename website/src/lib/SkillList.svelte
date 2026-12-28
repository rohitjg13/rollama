<!-- Robot skills as a list. With `arm`, the best ones for that arm come first. Without it, static/arms.js can do
the same for the arm that a visitor chooses. -->
<script lang="ts">
  import { arms, fitting, titleOfArm, VERDICTS, type BuiltIn, type Shared } from "#lib/listing.ts";
  import Results from "#lib/Results.svelte";

  const { builtIn = [], shared = [], arm }: { builtIn?: BuiltIn[]; shared?: Shared[]; arm?: string } = $props();

  // The same 1 as in static/arms.js, for shared ones that aren't compared yet.
  const rank = (skill?: { fits: BuiltIn["fits"] }) => skill?.fits.find((fit) => fit.arm === arm)?.rank ?? 1;
  const all = $derived([
    ...builtIn.map((about) => ({ about, compared: about, by: "", gone: null })),
    ...shared.map((about) => ({ about, compared: about.gone ? undefined : about.compared, by: about.author, gone: about.gone })),
  ]);
  const ordered = $derived(arm ? all.toSorted((one, other) => rank(other.compared) - rank(one.compared)) : all);
</script>

<ul class="today ranked">
  {#each ordered as { about, compared, by, gone }}
    <li data-words={[about.name, about.description, ...about.tags].join(" ").toLowerCase()}
      data-tags={about.tags.join(" ")} data-kind={about.kind} data-from={by ? "others" : "us"}>
      <h3><a href="/skills/{about.name}/">{about.name}</a></h3>
      <p>{about.description}</p>
      {#if by && !gone}<p>By <a href="/by/{by}/">{by}</a>. Nobody has checked it.</p>{/if}
      {#if compared}
        {#each compared.fits.filter((fit) => !arm || fit.arm === arm) as fit}
          <p class="fit" data-arm={arm ? undefined : fit.arm} data-rank={fit.rank} hidden={!arm}>
            <b class={{ no: fit.level === "not compatible" }}>{VERDICTS[fit.level]}{arm ? "" : `: ${titleOfArm(fit.arm)}`}</b>
            <Results skill={compared} {fit} />
          </p>
        {/each}
        {#if !arm}
          <p class="fit" data-any><span>Fits {fitting(compared.fits).length} of {arms.length} built-in arms.</span>
          <span>{compared.fits.some((fit) => fit.real) ? "Tested on real arms." : "Untested on hardware."}</span></p>
        {/if}
      {:else}
        <p class="fit">{#if gone}<b class="no">{gone}</b>{:else}
          <span>Untested on hardware. We haven’t compared it with the arms yet.</span>{/if}</p>
      {/if}
      {#if about.tags.length}<p class="tags">{about.tags.join(", ")}</p>{/if}
    </li>
  {/each}
</ul>
