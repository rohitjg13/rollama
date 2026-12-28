<script lang="ts">
  import Meta from "#lib/Meta.svelte";

  const { data, params } = $props();
</script>

<Meta title="{data.title} | ropaca" description={data.summary} />

<div class="guide">
  <article>
    <p><a href="/docs/">All guides</a></p>
    {#if data.sections.length > 2}
      <details>
        <summary>On this page</summary>
        <ul>
          {#each data.sections as section}
            <li><a href="#{section.id}">{@html section.name}</a></li>
          {/each}
        </ul>
      </details>
    {/if}
    {@html data.html}
    <p class="note"><a href={data.source}>This page on GitHub</a></p>
  </article>
  <nav aria-label="Guides">
    {#each data.groups as group}
      <h2>{group.name}</h2>
      <ul>
        {#each group.guides as guide}
          <li><a href="/docs/{guide.slug}/" aria-current={guide.slug === params.guide ? "page" : undefined}>{guide.title}</a></li>
        {/each}
      </ul>
    {/each}
  </nav>
</div>
