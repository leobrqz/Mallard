# Mallard product page

This folder is a standalone static site. It is separate from the Svelte server panel.

## Publish

Use the contents of `web/` as the site root. The runtime files are `index.html`, `style.css`, `site.js`, `lake.js` and the whole `assets/` directory. Keep filenames and capitalization intact. No build command, package install, API keys or URL rewrites are needed.

- **GitHub Pages** — [the deployment workflow](../.github/workflows/pages.yml) publishes the runtime files to [the Mallard site](https://leonardobriquezi.me/Mallard/) when a push to `main` changes `web/` or the workflow. You can also run **Publish Mallard website** manually from Actions.
- **SourceForge** — upload these files to the project's web directory with `index.html` at the desired entry point.

For a local preview, open `index.html` directly or run `python -m http.server 8080 --bind 127.0.0.1 --directory web` from the project root. Clipboard copying works on localhost and HTTPS. On other origins the page can select the commands for manual copying.

## Maintain

- The version, download links, checksums and Windows instructions are in `index.html`. They target [Mallard 4.11.1](https://github.com/leobrqz/Mallard/releases/tag/v4.11.1-mallard). Linux uses the same source ZIP link as the explicit source download. Its commands are in `site.js`.
- The tour uses unmodified captures from `docs/mallard/evidence/screenshots/`. The visible screen names map to lowercase PNG names under `assets/tour/`. Keep slide captions in the same order as the buttons.
- The fonts DM Sans and Jersey 10 are self-hosted. Their license files are in `assets/fonts/`.
- The duck, lettering and feature icons are SVGs. `lake.js` adds effects to the two landscape compositions and plays a synthesized loop only after a visitor enables sound.
- The two WebP backgrounds were made with the built-in image generation tool and encoded at quality 94. The desktop scene was the input for the portrait version. The original prompts are recorded below.

<details>
<summary>Landscape prompts</summary>

### assets/lake.webp

```text
Use case: stylized-concept
Asset type: full-bleed website landscape background, landscape widescreen 16:9 composition. No text or UI, full frame illustration only.
Make a masterfully art-directed, richly colored and luminous hand-crafted 16-bit PIXEL ART panorama. A quiet Minecraft-inspired block world by a lake at magical late blue twilight, viewed from barely above water level. Beautiful nostalgic title screen landscape. Jaw-dropping lighting and depth. Stylized blocky cubes and square pixel clusters, stepped silhouettes, slight hand-dithering, very crisp true pixel art. NOT realistic or painterly.
Composition important: horizon sits low at 72% down the image. Big, serene, open sky in the upper two thirds, deep midnight navy blue at the top blending down into rich royal blue and periwinkle, finally a narrow glowing band of peach golden coral at the far horizon behind distant layers of desaturated lavender and purple blocky mountain silhouettes, distant valley in the middle. A scattering of tiny stars, a few four-point pixel glints. Long horizontal stepped pixel clouds in rich blue-purple edged with luminous salmon-pink, mostly towards the left and right sides. The central 50% width from the top to 55% down should be clear calm deep blue sky negative space for later white typography. No moon, no sun.
On the right shore at the right fifth of the image, an inviting detailed voxel wooden survival cottage with a steep stepped spruce roof, warmly glowing amber square windows, little chimney and a plank fishing pier with lantern, reflected into water. Surround it with blocky terraced grassy islands, wildflowers and tall dark pine trees with cubic foliage. Left edge framing silhouettes of closer majestic blocky spruce trees on stacked grass and stone block cliffs with a narrow glistening cascading waterfall. Bottom 28% of image is a tranquil luminous indigo blue lake with horizontal streaks of pixel reflections of the sky and the warm golden lights from the cabin. Open water in center bottom. Frame just the very bottom corners with dark near silhouetted grass blocks, pixel reeds, small flowers and a few golden fireflies. Strong atmospheric perspective, emotive, peaceful, inviting, extraordinary attention to detail. Deep cool shadows in indigo and evergreen teal set against glowing orange lights. Restrained deliberate pixel art clusters like a beautiful indie game, no blurry brush strokes, no photorealism, no 3d render.
No people, no animals, no characters, no floating islands, NO TEXT, no symbols, no lettering, no logos, no borders, no watermarks.
```

### assets/lake-portrait.webp

```text
Use case: stylized-concept
Asset type: portrait mobile wallpaper for the same website hero
Input image 1: the desktop landscape artwork to reframe as a tall 9:19 portrait image. Re-compose just the crop/layout to preserve both the cabin on right and waterfall on left on a narrow vertical aspect ratio. Keep IDENTICAL vivid 16 bit pixel art style, rich blue night sky colors and textures, mood, mountains, lake, voxel stepped trees, voxel wood cottage and golden windows.
IMPORTANT: very tall portrait composition. The upper 58% of the portrait should be almost entirely empty deep cobalt-blue midnight sky, a small scattering of tiny pixel stars, leave this whole space clear deep blue for later white typography. Even the top corners should be dark blue sky, no large tree. Move all the landscape elements down. Position the cabin in the right quarter with its roof starting at 63% from top, the tall spruce trees starting halfway down on the far sides only (framing). Waterfall on left and blocky grassy terrain and details. Tiny narrow pink-orange sunset on the horizon at 74% down. Lake at bottom 20%, with golden pixel reflections, framed by grass in bottom corners. Detailed original color and pixel art style. No people, no animals, no text, no UI, no borders.
```

</details>
