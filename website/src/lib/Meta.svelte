<!-- What search engines and chat programs show of a page. -->
<script lang="ts">
  import { page } from "$app/state";

  const { title, description }: { title: string; description: string } = $props();
</script>

<svelte:head>
  <title>{title}</title>
  <meta name="description" content={description}>
  <link rel="canonical" href={page.url.href}>
  <meta property="og:type" content="website">
  <meta property="og:site_name" content="ropaca">
  <meta property="og:title" content={title}>
  <meta property="og:description" content={description}>
  <meta property="og:url" content={page.url.href}>
  <meta property="og:image" content="{page.url.origin}/social-preview.png">
  <meta property="og:image:width" content="1200">
  <meta property="og:image:height" content="630">
  <meta property="og:image:alt" content="Run any robot skill with one command. A simulated robot arm lifts a red cube.">
  <meta name="twitter:card" content="summary_large_image">
</svelte:head>
