import { DataArrayTexture, NearestFilter, NearestMipmapLinearFilter, RepeatWrapping } from 'three';

// Only read the block images that have a matching surface in this scene.
const blocks = ['stone', 'dirt', 'grass_block_top', 'grass_block_side', 'spruce_leaves',
  'spruce_log', 'spruce_log_top', 'spruce_planks', 'normal_spruce_leaves_bottom', 'cobblestone'];
const size = 64;
const stride = size * size * 4;

export function blockTexture() {
  const texture = new DataArrayTexture(new Uint8Array(stride * blocks.length), size, size, blocks.length);
  texture.magFilter = NearestFilter;
  texture.minFilter = NearestMipmapLinearFilter;
  texture.wrapS = texture.wrapT = RepeatWrapping;
  texture.generateMipmaps = true;
  texture.needsUpdate = true;
  return texture;
}

// Embed only the scene's materials so it also works over file://.
export async function loadDefaults(texture) {
  const ctx = document.createElement('canvas').getContext('2d',{willReadFrequently:true});
  ctx.canvas.width = ctx.canvas.height = size;
  ctx.imageSmoothingEnabled = false;
  await Promise.all(blocks.map(async (name,id) => {
    const png = require('./blocks/' + name + '.png');
    const bitmap = await createImageBitmap(new Blob([png], {type:'image/png'}));
    ctx.clearRect(0,0,size,size);
    ctx.drawImage(bitmap,0,0,size,size);
    bitmap.close();
    texture.image.data.set(ctx.getImageData(0,0,size,size).data,id*stride);
  }));
  texture.needsUpdate = true;
}
