<!-- Robot skills as a list. With `arm`, the best ones for that arm come first. Without it, static/arms.js can do
the same for the arm that a visitor chooses. -->
<script lang="ts">
  import { arms, fitting, titleOfArm, VERDICTS, type BuiltIn, type Shared } from "#lib/listing.ts";
  import Results from "#lib/Results.svelte";

  const { builtIn = [], shared = [], arm }: { builtIn?: BuiltIn[]; shared?: Shared[]; arm?: string } = $props();

  const rank = (skill: BuiltIn) => skill.fits.find((fit) => fit.arm === arm)?.rank ?? 0;
  const ordered = $derived(arm ? builtIn.toSorted((one, other) => rank(other) - rank(one)) : builtIn);
  const words = (skill: BuiltIn | Shared) => [skill.name, skill.description, ...skill.tags].join(" ").toLowerCase();
</script>

<ul class="today ranked">
  {#each ordered as skill}
    <li data-words={words(skill)} data-tags={skill.tags.join(" ")} data-kind={skill.kind} data-from="us">
      <h3><a href="/skills/{skill.name}/">{skill.name}</a></h3>
      <p>{skill.description}</p>
      {#each skill.fits.filter((fit) => !arm || fit.arm === arm) as fit}
        <p class="fit" data-arm={arm ? undefined : fit.arm} data-rank={fit.rank} hidden={!arm}>
          <b class={{ no: fit.level === "not compatible" }}>{VERDICTS[fit.level]}{arm ? "" : `: ${titleOfArm(fit.arm)}`}</b>
          <Results {skill} {fit} />
        </p>
      {/each}
      {#if !arm}
        <p class="fit" data-any><span>Fits {fitting(skill.fits).length} of {arms.length} built-in arms.</span>
        <span>{skill.fits.some((fit) => fit.real) ? "Tested on real arms." : "Untested on hardware."}</span></p>
      {/if}
      {#if skill.tags.length}<p class="tags">{skill.tags.join(", ")}</p>{/if}
    </li>
  {/each}
  {#each shared as skill}
    <li data-words={words(skill)} data-tags={skill.tags.join(" ")} data-kind={skill.kind} data-from="others">
      <h3><a href="/skills/{skill.name}/">{skill.name}</a></h3>
      <p>{skill.description}</p>
      <p class="fit">{#if skill.gone}<b class="no">{skill.gone}</b>{:else}
        <span>By <a href="/by/{skill.author}/">{skill.author}</a>. Nobody has checked it.</span>
        <span>Untested on hardware. We don’t know which arms it fits.</span>{/if}</p>
      {#if skill.tags.length}<p class="tags">{skill.tags.join(", ")}</p>{/if}
    </li>
  {/each}
</ul>
