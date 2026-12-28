<script lang="ts">
  import Clip from "#lib/Clip.svelte";
  import Command from "#lib/Command.svelte";
  import { https, madeWith, type BuiltIn } from "#lib/listing.ts";
  import Meta from "#lib/Meta.svelte";
  import Fits from "#lib/Fits.svelte";
  import Needs from "#lib/Needs.svelte";

  const { skill }: { skill: BuiltIn } = $props();
  const untested = $derived(!skill.fits.some((fit) => fit.real));
  const tested = $derived(skill.fits.some((fit) => fit.results.length));
  const alt = $derived(`A robot arm in a simulation. The robot skill: ${skill.description}`);
</script>

<Meta
  title="{skill.name}, a robot skill | ropaca"
  description="{skill.description.replace(/\.$/, "")}. Which arms it fits, and how often it worked in simulation.{untested ? " Untested on hardware." : ""}"
  picture={skill.clip ? { file: `/${skill.name}-still.webp`, width: 960, height: 600, alt } : undefined} />

<p><a href="/skills/">All robot skills</a></p>
<h1>{skill.name}</h1>
<p class="lead">{skill.description}</p>
{#if untested}<div class="state"><p><strong>Untested on hardware.</strong> Success in simulation says little about a real arm.</p></div>{/if}
{#if skill.warning}<p><strong>{skill.warning}</strong></p>{/if}
{#if skill.about}<p>{skill.about}</p>{/if}

<Command text={skill.command} label="Command to run it" />
<p>{#if skill.command.includes(" --sim")}With <code>--sim</code>, nothing real moves.{/if} To try it with
<a href="/arms/">another arm</a>, add <code>--arm</code> and its name. No ropaca yet? <a href="/">Install it first</a>.</p>

{#if skill.clip}
  <Clip name={skill.name} {alt} caption="This is a simulation, not a real arm." />
{/if}

<Needs {skill} />
<Fits name={skill.name} {skill} />
{#if tested}
  <p class="note">Each number is a count, with the range that the true rate probably lies in.
  <a href="https://github.com/rohitjg13/ropaca/blob/main/docs/results.json">All results, with the commands to repeat them</a>.</p>
{/if}

<h2>About it</h2>
<dl class="facts">
  <dt>Made by</dt><dd>ropaca. It comes with the program.</dd>
  <dt>Made with</dt><dd>{madeWith(skill.kind)}</dd>
  <dt>Version</dt><dd>{skill.version}</dd>
  <dt>Licence</dt><dd>{skill.license}</dd>
  <dt>Source</dt><dd><a href={https(skill.source)}>{skill.name} on GitHub</a></dd>
</dl>
