<script lang="ts">
  import { X, ExternalLink, Scale, GitBranch, PlugZap } from '@lucide/svelte';
  import DuckLogo from './DuckLogo.svelte';
  import { ui } from '../lib/ui.svelte';
  import type { MeData } from '../lib/types';

  let { me }: { me: MeData } = $props();

  function onKey(e: KeyboardEvent) {
    if (e.key === 'Escape' && ui.aboutOpen) ui.aboutOpen = false;
  }
</script>

<svelte:window onkeydown={onKey} />

{#if ui.aboutOpen}
  <div class="dialog-overlay animate-fade" role="presentation" onmousedown={(e) => { if (e.target === e.currentTarget) ui.aboutOpen = false; }}>
    <div class="about animate-pop" role="dialog" aria-modal="true" aria-labelledby="about-title">
      <div class="about-head">
        <div class="about-brand">
          <span class="mark"><DuckLogo size={30} /></span>
          <div>
            <h2 id="about-title">Mallard</h2>
            <p>Local build · {me.product.version} · GPLv3</p>
          </div>
        </div>
        <button class="icon-btn" onclick={() => (ui.aboutOpen = false)} aria-label="Close"><X size={16} /></button>
      </div>

      <div class="about-body scroll-thin">
        <section>
          <h3><GitBranch size={14} /> Source &amp; attribution</h3>
          <p>
            Mallard is an independently branded derivative of
            <a href="https://gitlab.com/crafty-controller/crafty-4" target="_blank" rel="noopener noreferrer">Crafty Controller 4 <ExternalLink size={12} /></a>,
            distributed under the GNU General Public License v3.0. The Crafty copyright, warranty and license notices are preserved in this repository.
            Mallard's interface, catalog and extensions are modifications dated 15 December 2026.
          </p>
          <p class="mono note">Baseline: Crafty Controller {me.product.version}</p>
        </section>

        <section>
          <h3><Scale size={14} /> License</h3>
          <p>
            This program is free software: you can redistribute it and/or modify it under the terms of the GNU General Public License as published by the Free Software Foundation, version 3.
            It is distributed in the hope that it will be useful, but WITHOUT ANY WARRANTY. Full text: <span class="mono">LICENSE</span> in the source tree.
          </p>
        </section>

        <section>
          <h3><PlugZap size={14} /> Completion &amp; bridge</h3>
          <p>
            Console suggestions come from Mallard's local, version-aware command index and the latest real server ping sample. {me.bridge.reason}.
            The Paper companion boundary is defined in the backend, but no plugin or enhanced completion provider is installed in this build.
          </p>
        </section>

        <section>
          <h3>Bundled assets</h3>
          <p>Inter and JetBrains Mono (SIL Open Font License), Lucide icons (ISC), Apache ECharts (Apache-2.0), Svelte (MIT). No upstream Crafty branding is used in the Mallard interface.</p>
        </section>
      </div>
    </div>
  </div>
{/if}

<style>
  .dialog-overlay {
    position: fixed;
    inset: 0;
    z-index: 115;
    display: flex;
    align-items: center;
    justify-content: center;
    padding: 16px;
    background: rgba(2, 6, 5, 0.58);
    backdrop-filter: blur(4px);
  }
  .about {
    width: min(560px, 100%);
    max-height: min(620px, 86vh);
    display: flex;
    flex-direction: column;
    background: var(--surface);
    border: 1px solid var(--border-strong);
    border-radius: 12px;
    box-shadow: var(--shadow);
    overflow: hidden;
  }
  .about-head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    padding: 14px 16px;
    border-bottom: 1px solid var(--border);
  }
  .about-brand {
    display: flex;
    align-items: center;
    gap: 10px;
  }
  .mark {
    color: var(--accent);
    display: inline-flex;
  }
  h2 {
    margin: 0;
    font-size: 15px;
    font-weight: 640;
  }
  .about-brand p {
    margin: 1px 0 0;
    color: var(--muted);
    font-size: 11.5px;
  }
  .about-body {
    padding: 6px 16px 16px;
    overflow-y: auto;
  }
  section {
    padding: 13px 0;
    border-bottom: 1px solid var(--border);
  }
  section:last-child {
    border-bottom: none;
    padding-bottom: 2px;
  }
  h3 {
    display: flex;
    align-items: center;
    gap: 7px;
    margin: 0 0 6px;
    color: var(--text-soft);
    font-size: 12px;
    font-weight: 620;
  }
  p {
    margin: 0 0 6px;
    color: var(--muted);
    font-size: 12.5px;
    line-height: 1.58;
  }
  p:last-child {
    margin-bottom: 0;
  }
  a {
    color: var(--accent-bright);
    text-decoration: underline;
    text-underline-offset: 2px;
    display: inline-flex;
    align-items: center;
    gap: 2px;
  }
  .note {
    font-size: 11.5px;
    color: var(--faint);
  }
</style>
