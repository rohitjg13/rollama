<script lang="ts">
  import Clip from "#lib/Clip.svelte";
  import Command from "#lib/Command.svelte";
  import { arms, builtIn, shared } from "#lib/listing.ts";
  import Meta from "#lib/Meta.svelte";

  const FILMS = ["pick-cube", "stack-cubes", "sort-by-colour", "draw-shape", "tic-tac-toe", "press-button", "dance"];
  const films = FILMS.flatMap((name) => builtIn.filter((skill) => skill.name === name && skill.clip));

  // The whole file without its imports. tests/test_readme.py compares it with skills/pick-cube/skill.py.
  const CODE = `@skill
def pick_cube(ctx: Context, object: str, speed: float) -> Result:
    target = ctx.vision.find(object)
    if target is None:
        return ctx.fail("object_not_found", f"I can't see a {object}.")

    grasp = ctx.grasp.top_down(target)
    if not ctx.arm.can_reach(grasp):
        return ctx.fail("out_of_reach", f"The {object} is somewhere this arm can't pick it up.")

    ctx.gripper.open()
    ctx.arm.move_above(grasp, speed=speed)
    ctx.arm.move_to(grasp, speed=speed / 2)
    ctx.gripper.close()
    ctx.arm.lift(0.06, speed=speed)
    return ctx.check_success()
`;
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
  <div class="lead">
    <p>A robot skill is a small program, such as “pick up the red cube”. Many are written for one kind of robot arm,
    and don’t work on any other.</p>
    <p>ropaca runs the same skill on different arms: the arm you bought, the arm you built, or no arm at all.</p>
  </div>

  <Clip name="two-arms" height={400}
    alt="Two very different robot arms in a simulation, a yellow one and a larger black one, each pick up a red cube"
    caption="The same skill on two arms, an SO-101 and a WidowX 250 S. Both are simulated." />

  <div class="state">
    <p><strong>So far, everything is simulated. We have not tested anything on a real arm.</strong></p>
    <p>The parts for real arms are written, but nobody has tried them yet. Success in simulation says little
    about a real arm.</p>
  </div>

  <div class="try">
    <h2>Try it without a robot</h2>
    <p><a href="https://docs.astral.sh/uv/getting-started/installation/">Install uv</a> first. It is a free tool
    that installs Python programs. Then type this in a terminal:</p>
    <Command text={"uv tool install ropaca\nropaca demo"} label="Commands to install and try ropaca" button="Copy both commands" />
    <p>A page opens in your browser, and a simulated arm starts to move. You need Linux or a Mac with Apple
    silicon. On Windows, ropaca can only simulate. An automatic test tries that on GitHub's
    computers, but no person has used it there yet.</p>
  </div>
</div>

<section class="story" aria-labelledby="story">
  <div class="stage">
    <h2 id="story">What happens when you run a skill</h2>
    <div class="mats">
      <figure data-links="13 12" data-shoulder="7" data-hand="6">
        <svg viewBox="-7 -34 54 40" aria-hidden="true"></svg>
        <figcaption><b>Small arm</b></figcaption>
      </figure>
      <figure data-links="20 18" data-shoulder="9" data-hand="7">
        <svg viewBox="-7 -34 54 40" aria-hidden="true"></svg>
        <figcaption><b>Long arm</b></figcaption>
      </figure>
    </div>
    <ol class="steps">
      <li>
        <h3>You type one command</h3>
        <p><code>ropaca run pick-cube --object "red cube"</code></p>
        <p>It says what to do, and nothing about motors or joints.</p>
      </li>
      <li>
        <h3>ropaca checks whether your arm can do it</h3>
        <p>Every skill says what it needs, such as two fingers and how far the hand has to reach. If your arm can’t do
        it, you hear why before anything moves.</p>
      </li>
      <li>
        <h3>It looks for the cube</h3>
        <p>A camera takes a picture of the table. ropaca finds the red cube in it, and works out how far away it is.</p>
      </li>
      <li>
        <h3>It works out how this arm has to bend</h3>
        <p>Both hands go to the same place, but the joints of each arm need other angles. The skill never hears of
        them. A safety check looks at every step, and holds the arm back at its limits.</p>
      </li>
      <li>
        <h3>It lifts the cube, and checks that it worked</h3>
        <p>So you get an answer and not a guess. <code>ropaca test</code> does this many times with a new table each
        time, and counts.</p>
      </li>
    </ol>
  </div>
</section>
<p class="note">These two arms are a drawing, not the simulator.</p>

<section class="try-reach" aria-labelledby="reach">
  <h2 id="reach">Can your arm reach it?</h2>
  <p>ropaca knows the lengths of an arm. So it can say which skills suit it, and why one doesn’t.</p>

  <p class="control" hidden>
    <label for="distance">Move the slider to move the cube:</label>
    <output for="distance" aria-live="off">27&nbsp;cm</output>
    <input id="distance" type="range" min="10" max="42" value="27" step="1">
  </p>

  <div class="mats">
    <figure data-links="13 12" data-shoulder="7" data-hand="6">
      <svg viewBox="-7 -34 54 40" role="img" aria-label="Side view of a small arm stretching towards a cube 27 cm away and stopping short"></svg>
      <figcaption><b>Small arm</b> <span>Can’t do it. The cube is at 27&nbsp;cm and this arm stops at 24&nbsp;cm.</span></figcaption>
    </figure>
    <figure data-links="20 18" data-shoulder="9" data-hand="7">
      <svg viewBox="-7 -34 54 40" role="img" aria-label="Side view of a long arm holding a cube 27 cm away"></svg>
      <figcaption><b>Long arm</b> <span>Can do it. The cube is at 27&nbsp;cm and this arm reaches 38&nbsp;cm.</span></figcaption>
    </figure>
  </div>
</section>

<section aria-labelledby="films">
  <h2 id="films">What the arms can do</h2>
  <p>These skills come with ropaca. Each one has a page that says which arms it fits and how often it worked. The simulated
  SO-101 picked up a red cube in 100 of 100 trials.
  <a href="https://github.com/rohitjg13/ropaca#does-it-work">See all results, including the bad ones</a>.</p>
  <div class="films">
    <div class="choose" role="group" aria-label="Choose a film" hidden>
      {#each films as skill, n}
        <button type="button" aria-pressed={n === 0} aria-controls="film-{skill.name}">{skill.name}</button>
      {/each}
    </div>
    {#each films as skill}
      <div class="film" id="film-{skill.name}">
        <div>
          <h3>{skill.description}</h3>
          <Command text={skill.command} label="Command to run {skill.name}" />
          <p><a href="/skills/{skill.name}/">About {skill.name}</a></p>
        </div>
        <Clip name={skill.name} lazy alt="A robot arm in a simulation. The robot skill: {skill.description}" caption="A simulated SO-101, not a real arm." />
      </div>
    {/each}
  </div>
  <p><a href="/skills/">All skills</a></p>
</section>

<section class="beside" aria-labelledby="code">
  <div>
    <h2 id="code">A whole skill is this short</h2>
    <p>This is the one that picks up a cube. There are no motors, no pins and no joint angles in it, so nothing ties it to one
    arm. The same file works on eight simulated arms.</p>
    <p><a href="/docs/first-skill/">Make your own in 10 minutes</a>. It helps if you have seen a little Python before.</p>
    <p>You can also share it. {shared.length === 1 ? "One shared skill is" : `${shared.length} shared skills are`} in
    <a href="/skills/">the public list</a> so far. <a href="/docs/share-a-skill/">How sharing works</a>.</p>
  </div>
  <!-- svelte-ignore a11y_no_noninteractive_tabindex (the keyboard must be able to scroll it on a phone) -->
  <pre class="code" tabindex="0" aria-label="The code of pick-cube"><code>{CODE}</code></pre>
</section>

<section aria-labelledby="network">
  <h2 id="network">One neural network for any arm that fits</h2>
  <p>A network that has learned with one arm usually fails with another. <a href="/skills/pick-red-cube/">Ours</a> never
  sees an arm: ropaca hides it in the camera’s picture, and the network only says where the hand should go.</p>
  <p>Tested on eight so far, all simulated. It learned with four of them, and picks up a red cube with all
  eight: in 85 to 100 of 100 trials, depending on the arm. <a href="/skills/put-red-cube/">A second one</a> puts
  it into an area on the left. They don’t run on Windows yet.</p>
  <Clip name="network" height={540} lazy
    alt="Eight different simulated robot arms pick up the same red cube at the same time. Four of them are marked as never seen by the network"
    caption="The same network moves all eight. This is a scene that all of them managed." />
</section>

<section aria-labelledby="arms">
  <h2 id="arms">Nine arms are built in</h2>
  <p>You can use all of them in simulation. Add <code>--arm</code> and the arm’s short name to a command, such as
  <code>--arm panda</code>. Not every skill suits every arm.</p>
  <ul class="lineup">
    {#each arms as arm}
      <li><a href="/arms/{arm.name}/"><img src="/arms/{arm.name}.webp" width="960" height="600" alt="" loading="lazy">{arm.title}</a></li>
    {/each}
  </ul>
</section>

<section aria-labelledby="tried">
  <h2 id="tried">What has been tried, and what hasn’t</h2>
  <dl class="facts tried">
    <dt>No arm at all</dt>
    <dd><b>Works.</b> All results on this site come from simulated runs.</dd>
    <dt>A real SO-101</dt>
    <dd><b>Nobody has tried it.</b> Setup, calibration and moving it by hand are written.</dd>
    <dt>An arm you built</dt>
    <dd><b>Nobody has tried it.</b> For hobby servos and an ESP32, a small and cheap computer board. You measure the arm with a
    ruler, and ropaca draws a model of it. <a href="/docs/add-your-arm/">How that works</a>.</dd>
    <dt>An arm in ROS&nbsp;2</dt>
    <dd><b>Only in simulation.</b> ROS&nbsp;2 and MoveIt are common programs for robots. ropaca can move an arm that runs there, and
    MoveIt can move one that runs in ropaca. <a href="/docs/ros/">How that works</a>.</dd>
  </dl>
  <p>Do you have a real arm? <a href="https://github.com/rohitjg13/ropaca/issues">Tell us</a> if you would like to be the first.</p>
</section>
