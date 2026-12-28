<script lang="ts">
  import Command from "#lib/Command.svelte";
  import { https, madeWith, type Shared } from "#lib/listing.ts";
  import Fits from "#lib/Fits.svelte";
  import Meta from "#lib/Meta.svelte";
  import Needs from "#lib/Needs.svelte";

  const { skill }: { skill: Shared } = $props();
</script>

<Meta
  title="{skill.name}, a shared robot skill | ropaca"
  description="{skill.description.replace(/\.$/, "")}. Shared by {skill.author}. Nobody has checked it, and it is untested on hardware." />

<p><a href="/skills/">All robot skills</a></p>
<h1>{skill.name}</h1>
<p class="lead">{skill.description}</p>

{#if skill.gone}
  <div class="state"><p><strong>You can’t install this.</strong> {skill.gone}</p></div>
{:else}
  <div class="state">
    <p><strong>This code runs with your permissions. Nobody has checked that it is safe.</strong></p>
    <p>It can do everything that you can do on your computer. Look at <a href={https(skill.source)}>its code</a> first,
    and only install it if you trust {skill.author}.</p>
  </div>
  <Command text={`ropaca pull ${skill.name}\nropaca run ${skill.name} --help`} label="Commands to install it and see its options" button="Copy both commands" />
  <p>ropaca asks before it installs anything.</p>

  <h2>Does it work?</h2>
  <p>Untested on hardware. We have no results from a simulation either. Below is what {skill.author} says that it needs. That it
  fits an arm doesn’t mean that it works.</p>
  {#if skill.compared}
    {#if skill.compared.warning}<p><strong>{skill.compared.warning}</strong></p>{/if}
    <Needs skill={skill.compared} />
    <Fits name={skill.name} skill={skill.compared} />
  {:else}
    <p>We haven’t compared this version with the arms yet. Once it is installed, <code>ropaca check {skill.name}</code> does that.</p>
  {/if}
{/if}

<h2>About it</h2>
<dl class="facts">
  <dt>Made by</dt><dd><a href="/by/{skill.author}/">{skill.author}</a></dd>
  <dt>Made with</dt><dd>{madeWith(skill.kind)}</dd>
  <dt>Licence</dt><dd>{skill.license}</dd>
  <dt>Source</dt><dd><a href={https(skill.repository)}>{skill.repository.replace("https://", "")}</a></dd>
  <dt>Versions</dt>
  <dd><ul class="plain">{#each skill.versions as each}<li>{each.version}{each.gone ? `. ${each.gone}` : ""}</li>{/each}</ul></dd>
</dl>
