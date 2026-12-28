<!-- build.sh makes 404.html from this. nginx shows it for every address that isn't there. -->
<svelte:head>
  <title>Page not found - ropaca</title>
  <meta name="description" content="There is no page at this address.">
  <meta name="robots" content="noindex">
</svelte:head>

<h1>Page not found</h1>
<p class="lead">There is no page at this address. Maybe it has moved, or there is a typing mistake in it.</p>
<ul class="today">
  <li><h2><a href="/">Home</a></h2><p>What ropaca is, and how to try it.</p></li>
  <li><h2><a href="/skills/">Robot skills</a></h2><p>What an arm can do, and on which arms it works.</p></li>
  <li><h2><a href="/arms/">Arms</a></h2><p>The simulated arms that are built in.</p></li>
  <li><h2><a href="/docs/">Guides</a></h2><p>Write a robot skill, or add your own arm.</p></li>
</ul>
<p>Did a link lead you here? <a href="https://github.com/rohitjg13/ropaca/issues">Tell us which one</a>, please.</p>
