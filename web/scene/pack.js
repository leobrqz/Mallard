import { DataArrayTexture, NearestFilter, NearestMipmapLinearFilter, RepeatWrapping } from 'three';
import { unzipSync } from 'fflate';

// Only read the block images that have a matching surface in this scene.
const blocks = ['stone', 'dirt', 'grass_block_top', 'grass_block_side', 'spruce_leaves',
  'spruce_log', 'spruce_log_top', 'spruce_planks', 'dark_oak_planks', 'cobblestone'];
const size = 64;
const stride = size * size * 4;

// esbuild embeds the supplied PNGs so the page also works over file://.
export function loadDefaults(texture) {
  const files = blocks.map(name => new File([require('./blocks/' + name + '.png')], name + '.png'));
  return readPack(files, texture);
}

export function blockTexture() {
  const texture = new DataArrayTexture(new Uint8Array(stride * blocks.length), size, size, blocks.length);
  texture.magFilter = NearestFilter;
  texture.minFilter = NearestMipmapLinearFilter;
  texture.wrapS = texture.wrapT = RepeatWrapping;
  texture.generateMipmaps = true;
  texture.needsUpdate = true;
  return texture;
}

export async function readPack(files, texture) {
  const images = new Map();
  function collect(path, data) {
    const name = path.split('/').pop().toLowerCase().replace(/\.png$/, '');
    const id = blocks.indexOf(name);
    if (id >= 0) images.set(id, data);
  }
  for (const file of files) {
    if (file.size > 64 * 1024 * 1024) throw Error('Choose a ZIP under 64 MB or individual PNGs.');
    if (/\.zip$/i.test(file.name)) {
      const seen = new Set();
      const entries = unzipSync(new Uint8Array(await file.arrayBuffer()), {
        filter({name,originalSize}) {
          const match = name.match(/(?:^|\/)([a-z_]+)\.png$/);
          if (!match || !blocks.includes(match[1]) || seen.has(match[1]) || originalSize>1048576) return false;
          seen.add(match[1]);
          return true;
        }
      });
      for (const [name,data] of Object.entries(entries)) collect(name,data);
    } else if (/\.png$/i.test(file.name) && file.size<=1048576) {
      collect(file.name,new Uint8Array(await file.arrayBuffer()));
    }
  }
  if (!images.size) throw Error('No supported block PNGs found. Try stone.png or spruce_planks.png.');
  const canvas = document.createElement('canvas');
  canvas.width = canvas.height = size;
  const ctx = canvas.getContext('2d', {willReadFrequently:true});
  ctx.imageSmoothingEnabled = false;
  const pixels = texture.image.data.slice();
  for (const [id,data] of images) {
    const header = new DataView(data.buffer,data.byteOffset,data.byteLength);
    if (header.getUint32(0)!==0x89504e47 || header.getUint32(16)>1024 || header.getUint32(20)>4096)
      throw Error('Use block PNGs up to 1024 pixels wide.');
    const bitmap = await createImageBitmap(new Blob([data],{type:'image/png'}));
    ctx.clearRect(0,0,size,size);
    ctx.drawImage(bitmap,0,0,bitmap.width,bitmap.width,0,0,size,size);
    bitmap.close();
    pixels.set(ctx.getImageData(0,0,size,size).data,id*stride);
  }
  texture.image.data.set(pixels);
  texture.needsUpdate = true;
  return images.size;
}
