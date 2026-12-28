<script lang="ts">
  import Meta from "#lib/Meta.svelte";
</script>

<Meta
  title="ropaca: run any robot skill with one command"
  description="An open-source tool, in early development, for running robot-arm skills on the arm you bought, the arm you built, or no arm at all. So far, everything is simulated." />

<!-- Both scripts are plain files. Without them the page still says everything. -->
<svelte:head>
  <script src="/reach.js" defer></script>
  <script src="/page.js" defer></script>
</svelte:head>

<div class="hero">
  <h1>Run any robot skill with one command</h1>
  <p class="lead">On the arm you bought, the arm you built, or no arm at all.</p>

  <div class="state">
    <p><strong>So far, everything is simulated. We have not tested anything on a real arm.</strong></p>
    <p>The parts for real arms are written, but nobody has tried them yet. Success in simulation says little
    about a real arm.</p>
  </div>

  <div class="try">
    <h2>Try it without a robot</h2>
    <p><a href="https://docs.astral.sh/uv/getting-started/installation/">Install uv</a> first. It is a free tool
    that installs Python programs. Then type this in a terminal:</p>
    <!-- svelte-ignore a11y_no_noninteractive_tabindex (the keyboard must be able to scroll it on a phone) -->
    <pre id="commands" tabindex="0" aria-label="Commands to install and try ropaca"><code>uv tool install ropaca
ropaca demo</code></pre>
    <p class="action" hidden><button type="button" id="copy">Copy both commands</button>
    <span id="copied" role="status"></span></p>
    <p>A page opens in your browser, and a simulated arm starts to move. You need Linux or a Mac with Apple
    silicon. Nobody has tried it on Windows.</p>
  </div>

  <!-- svelte-ignore a11y_figcaption_index (the button below belongs to the clip) -->
  <figure class="clip">
    <picture>
      <source srcset="/pick-cube-still.webp" media="(prefers-reduced-motion: reduce)">
      <img src="/pick-cube.webp" width="960" height="600"
      alt="A yellow robot arm in a simulation reaches down to a red cube on a table, closes its gripper and lifts the cube">
    </picture>
    <figcaption>This is a simulated SO-101, not a real arm. It finds the cube in a simulated camera picture.</figcaption>
    <p class="action" hidden><button type="button" id="motion">Stop the clip</button></p>
  </figure>
</div>

<h2>Two arms, one job</h2>
<p>A skill is a small program, such as “pick up the cube”. ropaca works out from an arm’s geometry
whether its hand can get there, and says why when it can’t.</p>

<p class="control" hidden>
  <label for="distance">Move the slider to move the cube:</label>
  <output for="distance" aria-live="off">27&nbsp;cm</output>
  <input id="distance" type="range" min="10" max="42" value="27" step="1">
</p>

<div class="mats">
  <figure data-links="11 10" data-shoulder="7" data-hand="6">
    <svg viewBox="-7 -34 54 40" role="img" aria-label="Side view of a small arm stretching towards a cube 27 cm away and stopping short"></svg>
    <figcaption><b>Small arm</b> <span>Can’t do it. The cube is at 27&nbsp;cm and this arm stops at 20&nbsp;cm.</span></figcaption>
  </figure>
  <figure data-links="20 18" data-shoulder="9" data-hand="7">
    <svg viewBox="-7 -34 54 40" role="img" aria-label="Side view of a long arm holding a cube 27 cm away"></svg>
    <figcaption><b>Long arm</b> <span>Can do it. The cube is at 27&nbsp;cm and this arm reaches 38&nbsp;cm.</span></figcaption>
  </figure>
</div>
<p class="note">This is a drawing, not the simulator.</p>

<h2>What it can do today</h2>
<ul class="today">
  <li>
    <h3><a href="https://github.com/rohitjg13/ropaca#run-a-robot-skill">Six arms are built in</a></h3>
    <p>You can use them in simulation: SO-101, WidowX 250 S, Franka Panda, Kinova Gen3 lite, ReactorX-200 and
    the Koch low-cost arm.</p>
    <p>The simulated SO-101 picked up a red cube in 100 of 100 trials.
    <a href="https://github.com/rohitjg13/ropaca#does-it-work">See all results, including the bad ones</a>.</p>
  </li>
  <li>
    <h3><a href="/docs/add-your-arm/">Homemade arms</a></h3>
    <p>For arms with hobby servos and an ESP32, a small and cheap computer board. You measure the arm with a ruler,
    and ropaca draws a model of it. Not tested on a real arm yet.</p>
  </li>
  <li>
    <h3><a href="/docs/ros/">Arms in ROS&nbsp;2 and MoveIt</a></h3>
    <p>These are common programs for robots. ropaca can move an arm that runs in ROS&nbsp;2, and MoveIt can move an arm
    that runs in ropaca. Only tested in simulation.</p>
  </li>
  <li>
    <h3><a href="/docs/first-skill/">Your own robot skill in 10 minutes</a></h3>
    <p>Teach a simulated arm to draw a house. It helps if you have seen a little Python before.</p>
  </li>
</ul>
