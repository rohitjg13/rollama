<script lang="ts">
  import { arms, builtIn, fitting } from "#lib/listing.ts";
  import Meta from "#lib/Meta.svelte";

  const suits = (arm: string) => builtIn.filter((skill) => fitting(skill.fits).some((fit) => fit.arm === arm)).length;
</script>

<Meta
  title="Robot arms | ropaca"
  description="The robot arms that are built into ropaca, what they can lift and reach, and which robot skills fit them. Untested on hardware." />

<svelte:head><script src="/arms.js" defer></script></svelte:head>

<div class="guides">
  <h1>Robot arms</h1>
  <p class="lead">These are built in. You can try each of them in simulation, without owning it. We have not tested anything
  on a real arm.</p>
  <ul class="today ranked">
    {#each arms as arm}
      <li>
        {#if arm.picture}<img src="/arms/{arm.name}.webp" width="960" height="600" loading="lazy" alt="The {arm.title} in a simulation">{/if}
        <h2><a href="/arms/{arm.name}/">{arm.title}</a></h2>
        <p class="mine" data-arm={arm.name} data-rank="9" hidden>My arm</p>
        <p>{arm.joints} joints. {suits(arm.name)} of {builtIn.length} built-in robot skills fit it.</p>
      </li>
    {/each}
  </ul>
  <h2>Is yours missing?</h2>
  <p>You can <a href="/docs/add-your-arm/">describe your own arm</a>, also one that you built yourself with
  <a href="/docs/wiring/">hobby servos and an ESP32</a>. If it already runs in ROS&nbsp;2, there is <a href="/docs/ros/">a bridge</a>.
  All of this is untested on hardware.</p>
</div>
