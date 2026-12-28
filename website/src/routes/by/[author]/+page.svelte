<script lang="ts">
  import Meta from "#lib/Meta.svelte";
  import SkillList from "#lib/SkillList.svelte";

  const { data, params } = $props();
</script>

<Meta
  title="Robot skills by {params.author} | ropaca"
  description="The robot skills that {params.author} shares. Nobody has checked them." />

<div class="guides">
  <p><a href="/skills/">All robot skills</a></p>
  <h1>{params.author}</h1>
  <p class="lead">Shares {data.skills.length === 1 ? "one robot skill" : `${data.skills.length} robot skills`}.
  Nobody has checked {data.skills.length === 1 ? "it" : "them"}.</p>
  <p><a href="https://github.com/{params.author}">{params.author} on GitHub</a></p>
  <SkillList shared={data.skills} />
</div>
