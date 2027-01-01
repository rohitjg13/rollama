<script lang="ts">
  import Meta from "#lib/Meta.svelte";

  const { data } = $props();
</script>

<Meta
  title="Guides for ropaca"
  description="How to write a robot skill, add your own arm, and use ropaca with ROS 2 and LeRobot. Simulation only for now." />

<div class="guides">
  <h1>Guides</h1>
  <p class="lead">How to use ropaca, and how to add to it. Simulation only for now, yet to be tested on a real arm.</p>
  {#each data.groups as group}
    <h2>{group.name}</h2>
    <ul class="today">
      {#each group.guides as guide}
        <li>
          <h3><a href="/docs/{guide.slug}/">{guide.title}</a></h3>
          <p>{guide.summary}</p>
        </li>
      {/each}
    </ul>
  {/each}
  <h2>For developers</h2>
  <p>Notes on how ropaca itself works are <a href="https://github.com/rohitjg13/ropaca/tree/main/docs">on GitHub</a>.</p>
</div>
