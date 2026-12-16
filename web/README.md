# Mallard product page

Open `index.html` to preview the site. It runs independently of the server panel.

- `index.html` contains the release links, Windows portable instructions and FAQ.
- `site.js` handles the screenshot tour, Windows/Linux setup switch and navigation.
- `lake.js` handles camera controls, sound and the illustrated fallback.
- `scene/` contains the Three.js geometry, WebGL 2 shaders and WebAssembly light solver. The compiled script in `assets/lake/` runs offline.

Use the expand button to explore. Drag or press the arrow keys to move, switch between sunset and moonlight, and press Escape to return.

In explore mode, tap the waterfall for a burst of spray (**F**), the cabin to switch its lights (**C**), the sky for sparks (**S**) or the lake for ripples (**W**).

The grass block button loads local PNGs or a ZIP for this tab. Reload to restore the original materials. Supported filenames are `stone`, `cobblestone`, `dirt`, `grass_block_top`, `grass_block_side`, `spruce_leaves`, `spruce_log`, `spruce_log_top`, `spruce_planks` and `dark_oak_planks`, each ending in `.png`.

After editing the 3D source, run `npm ci` and `npm run build` inside `scene/` to regenerate `assets/lake/scene.js`.

The [screenshots](../docs/mallard/evidence/screenshots/) come from Mallard. Font licenses are in [assets/fonts](assets/fonts/).
