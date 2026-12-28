<script lang="ts">
  import { builtIn, shared } from "#lib/listing.ts";
  import Meta from "#lib/Meta.svelte";
  import MyArm from "#lib/MyArm.svelte";
  import SkillList from "#lib/SkillList.svelte";

  const others = shared.filter((skill) => !skill.gone);
  const all = [...builtIn, ...others];
  const tags = [...new Set(all.flatMap((skill) => skill.tags))].sort();
  const kinds = new Set(all.map((skill) => skill.kind));
</script>

<Meta
  title="Robot skills | ropaca"
  description="All robot skills that ropaca can run, which arms they fit, and how often they worked in simulation." />

<svelte:head><script src="/arms.js" defer></script></svelte:head>

<div class="guides">
  <h1>Robot skills</h1>
  <p class="lead">So far, everything is simulated. We have not tested anything on a real arm.</p>

  <!-- A choice for something that all of them have in common would be of no use. -->
  <search id="filters" class="fields" hidden>
    <p class="field"><label for="search">Search</label> <input id="search" type="search" autocomplete="off"></p>
    <MyArm />
    <p class="field"><label for="tags">About</label>
      <select id="tags"><option value="">Everything</option>{#each tags as tag}<option>{tag}</option>{/each}</select></p>
    {#if kinds.size > 1}
      <p class="field"><label for="kind">Made with</label>
        <select id="kind"><option value="">All</option><option value="coded">Code</option>
        <option value="learned">A neural network</option></select></p>
    {/if}
    {#if others.length}
      <p class="field"><label for="from">Made by</label>
        <select id="from"><option value="">Everybody</option><option value="us">ropaca, built in</option>
        <option value="others">Others, not checked</option></select></p>
    {/if}
    <p class="check" hidden><input id="only" type="checkbox"> <label for="only">Only what fits my arm</label></p>
  </search>
  <p id="count" role="status"></p>
  <SkillList {builtIn} shared={others} />
  <p id="nothing" class="action" hidden><button type="button">Show all robot skills</button></p>

  <h2>Is yours missing?</h2>
  <p><a href="/docs/first-skill/">Make your first robot skill in 10 minutes</a>. You need no robot.</p>
</div>
