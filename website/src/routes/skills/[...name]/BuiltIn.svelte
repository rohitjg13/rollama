<script lang="ts">
  import Clip from "#lib/Clip.svelte";
  import Command from "#lib/Command.svelte";
  import { https, titleOfArm, VERDICTS, type BuiltIn } from "#lib/listing.ts";
  import Meta from "#lib/Meta.svelte";
  import MyArm from "#lib/MyArm.svelte";
  import Results from "#lib/Results.svelte";

  const { skill }: { skill: BuiltIn } = $props();
  const untested = $derived(!skill.fits.some((fit) => fit.real));
  const tested = $derived(skill.fits.some((fit) => fit.results.length));
  const alt = $derived(`A robot arm in a simulation. The robot skill: ${skill.description}`);
</script>

<Meta
  title="{skill.name}, a robot skill | ropaca"
  description="{skill.description.replace(/\.$/, "")}. Which arms it fits, and how often it worked in simulation.{untested ? " Untested on hardware." : ""}"
  picture={skill.clip ? { file: `/${skill.name}-still.webp`, width: 960, height: 600, alt } : undefined} />

<svelte:head><script src="/arms.js" defer></script></svelte:head>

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

<h2>What it needs</h2>
<ul class="plain">{#each skill.needs as need}<li>{need}</li>{/each}</ul>
{#if skill.setup}<p><b>Before you start:</b> {skill.setup}</p>{/if}

{#if skill.options.length}
  <h2>Options</h2>
  <dl class="facts">
    {#each skill.options as option}
      <dt><code>{option.name}</code></dt>
      <dd>{option.help}
        <span>{option.default === null ? "You have to give this one." : `${option.default} if left out.`}{option.allowed ? ` Allowed: ${option.allowed}.` : ""}</span></dd>
    {/each}
  </dl>
{/if}

<h2>On each arm</h2>
<p><code>ropaca check {skill.name}</code> says the same about your own arm, and counts your own tests.</p>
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
{#if tested}
  <p class="note">Each number is a count, with the range that the true rate probably lies in.
  <a href="https://github.com/rohitjg13/ropaca/blob/main/docs/results.json">All results, with the commands to repeat them</a>.</p>
{/if}

<h2>About it</h2>
<dl class="facts">
  <dt>Made by</dt><dd>ropaca. It comes with the program.</dd>
  <dt>Made with</dt><dd>{skill.kind === "learned" ? "A neural network" : "Code"}</dd>
  <dt>Version</dt><dd>{skill.version}</dd>
  <dt>Licence</dt><dd>{skill.license}</dd>
  <dt>Source</dt><dd><a href={https(skill.source)}>{skill.name} on GitHub</a></dd>
</dl>
