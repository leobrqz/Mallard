# Mallard product page

Open `index.html` to preview the site. It runs independently of the server panel.

- `index.html` contains the release links, Windows portable instructions and FAQ.
- `site.js` handles the screenshot tour, Windows/Linux setup switch and navigation.
- `lake.js` handles camera controls, sound and the illustrated fallback.
- `scene/` contains the Three.js geometry, WebGL 2 shaders and WebAssembly light solver. The compiled script in `assets/lake/` runs offline.

The lake follows your device’s local time on a stylized 24-hour cycle with sunrise at 06:00 and sunset at 18:00. No location access is needed. Expand the scene and scrub the clock to preview any minute. Select **Live** to resync, drag or use the arrow keys to move, and press Escape to return.

In explore mode, tap the waterfall for a burst of spray (**F**), the cabin to switch its lights (**C**), the sky for sparks (**S**) or the lake for ripples (**W**).

After editing the 3D source, run `npm ci` and `npm run build` inside `scene/` to regenerate `assets/lake/scene.js`.

The [screenshots](../docs/mallard/evidence/screenshots/) come from Mallard. Font licenses are in [assets/fonts](assets/fonts/).
