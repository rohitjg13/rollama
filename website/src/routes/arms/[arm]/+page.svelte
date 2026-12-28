<script lang="ts">
  import Command from "#lib/Command.svelte";
  import { guides } from "#lib/guides.ts";
  import { builtIn, https, shared } from "#lib/listing.ts";
  import Meta from "#lib/Meta.svelte";
  import SkillList from "#lib/SkillList.svelte";

  const { data } = $props();
  const arm = $derived(data.arm);
  const guide = $derived(guides.find(({ slug }) => slug === `hardware-checklist-${arm.name}`));
  const tested = $derived(builtIn.some((skill) => skill.fits.some((fit) => fit.arm === arm.name && fit.real)));
  const alt = $derived(`The ${arm.title} in a simulation, on a table`);
  const SAID_BY = { estimated: "our estimate", measured: "measured", manufacturer: "says its maker" };
</script>

<Meta
  title="{arm.title}, a robot arm | ropaca"
  description="What the {arm.title} can lift and reach, and which robot skills fit it.{tested ? "" : " Untested on hardware."}"
  picture={arm.picture ? { file: `/arms/${arm.name}.webp`, width: 960, height: 600, alt } : undefined} />

<svelte:head>
  <script src="/page.js" defer></script>
  <script src="/arms.js" defer></script>
</svelte:head>

<div class="guides">
  <p><a href="/arms/">All arms</a></p>
  <h1>{arm.title}</h1>
  <div class="state">
    {#if tested}<p>{arm.real ? "" : "ropaca only simulates this arm."} The tests on real ones are below.</p>
    {:else}<p><strong>Untested on hardware.</strong> {arm.real
      ? "What ropaca needs to move a real one is written, but nobody has tried it."
      : "ropaca only simulates this arm so far. It has no driver for a real one."}</p>{/if}
  </div>
  <p class="action" hidden><button type="button" id="is-my-arm" value={arm.name}>This is my arm</button></p>

  {#if arm.picture}
    <figure class="clip">
      <img src="/arms/{arm.name}.webp" width="960" height="600" {alt}>
      <figcaption>This is a simulation, not a real arm.
      {#if arm.origin}Its model comes from others, <a href="https://github.com/rohitjg13/ropaca/blob/main/THIRD_PARTY.md">under their own licences</a>.{/if}</figcaption>
    </figure>
  {/if}

  <h2>What it can do</h2>
  <dl class="facts">
    <dt>Lifts</dt><dd>{arm.lifts_g} g, {SAID_BY[arm.lifts_source]}</dd>
    <dt>Picks things up</dt>
    <dd>{arm.reach_cm ? `From ${arm.reach_cm[0]} to ${arm.reach_cm[1]} cm straight ahead of it` : "Not from the table, with the hand pointing straight down"}
      <span>With the hand pointing straight down. We worked this out from its geometry.</span></dd>
    <dt>Joints</dt><dd>{arm.joints}, and the gripper</dd>
    <dt>Gripper</dt><dd>{arm.gripper}. It opens {arm.opens_mm} mm.</dd>
  </dl>

  <h2>Try it</h2>
  <Command text="ropaca control --sim --arm {arm.name}" label="Command to try this arm" />
  <p>You move a simulated one with the keyboard. For a robot skill, add <code>--arm {arm.name}</code> to its command.</p>

  <h2>Get or build one</h2>
  {#if arm.origin}<p>{arm.origin.kind === "Source" ? "Where our model of it comes from" : "Its original design"}:
    {arm.origin.by}, <a href={https(arm.origin.link)}>{arm.origin.name}</a>.</p>{/if}
  <p>{#if guide}If you have one, begin with <a href="/docs/{guide.slug}/">the checklist for the first time that it moves</a>
    and with <a href="/docs/safety/">how to stay safe</a>.
  {:else if !arm.real}If you have one that runs in ROS&nbsp;2, <a href="/docs/ros/">our bridge</a> may move it. Nobody has tried that.{/if}</p>

  <h2>Robot skills for it</h2>
  <p>Those that worked most reliably come first. Each number is a count, with the range that the true rate probably lies in.</p>
  <SkillList {builtIn} shared={shared.filter((skill) => !skill.gone)} arm={arm.name} />
</div>
