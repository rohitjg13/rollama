<!-- What search engines and chat programs show of a page. -->
<script lang="ts">
  import { page } from "$app/state";

  type Picture = { file: string; width: number; height: number; alt: string };
  const OURS: Picture = {
    file: "/social-preview.png",
    width: 1200,
    height: 630,
    alt: "Run any robot skill with one command. A simulated robot arm lifts a red cube.",
  };
  const { title, description, picture = OURS }: { title: string; description: string; picture?: Picture } = $props();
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
  <meta property="og:image" content="{page.url.origin}{picture.file}">
  <meta property="og:image:width" content={String(picture.width)}>
  <meta property="og:image:height" content={String(picture.height)}>
  <meta property="og:image:alt" content={picture.alt}>
  <meta name="twitter:card" content="summary_large_image">
</svelte:head>
