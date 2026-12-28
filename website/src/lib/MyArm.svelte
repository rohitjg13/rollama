<!-- A choice that static/arms.js remembers. Without JavaScript it stays hidden. -->
<script lang="ts">
  import { arms } from "#lib/listing.ts";
</script>

<p class="field" hidden>
  <label for="my-arm">My arm</label>
  <select id="my-arm">
    <option value="">None chosen</option>
    {#each arms as arm}<option value={arm.name}>{arm.title}</option>{/each}
  </select>
</p>
