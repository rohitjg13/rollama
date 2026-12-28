<!-- What a robot skill asks for, and its options. -->
<script lang="ts">
  import { type Compared } from "#lib/listing.ts";

  const { skill }: { skill: Compared } = $props();
</script>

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
