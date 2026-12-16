// A cell is one block. X is fastest, followed by depth and then height.
// Keep the first page free for the module. JS uploads the result as an RGBA 3D texture.
const W = 96, D = 80, H = 32, ROW = W * D, N = ROW * H;
const CELLS = 65536, OUT = CELLS + N, SOURCE = OUT + N * 4, ENERGY = SOURCE + N * 12;

@inline function voxel(i: i32): u8 { return load<u8>(CELLS + i); }
@inline function get(p: i32, i: i32, c: i32): f32 { return load<f32>(p + 12 * i + 4 * c); }
@inline function put(p: i32, i: i32, c: i32, v: f32): void { store<f32>(p + 12 * i + 4 * c, v); }

// Visibility toward the sky and the warm strip on the horizon. Needles transmit some light.
function ray(x:i32, z:i32, y:i32, dx:i32, dz:i32, dy:i32):f32 {
  let light:f32 = 1;
  for (let j = 1; j < 28; j++) {
    const a = x + ((dx*j+4)>>3), b = z + ((dz*j+4)>>3), h = y + ((dy*j+4)>>3);
    if (a<0 || a>=W || b<0 || b>=D || h>=H) break;
    const m = voxel(a + b*W + h*ROW);
    if (m==2) light *= 0.66;
    else if (m!=0 && m!=5) return 0;
  }
  return light;
}

export function bake(lamps:bool):void {
  for (let y=0;y<H;y++) for (let z=0;z<D;z++) for(let x=0;x<W;x++) {
    const i=x+z*W+y*ROW, m=voxel(i);
    const open = m==0 || m==5;
    let sky:f32=0, sun:f32=0;
    if(open) {
      sky=(ray(x,z,y,0,0,8)*2+ray(x,z,y,7,0,8)+ray(x,z,y,-7,0,8)
          +ray(x,z,y,0,7,8)+ray(x,z,y,0,-7,8))/6;
      sun=(ray(x,z,y,-3,8,2)+ray(x,z,y,-2,8,3))*.5;
    }
    store<u8>(OUT+i*4+3, u8(sun*255));
    for(let c=0;c<3;c++){
      const ambient:f32 = c==0 ? .40 : c==1 ? .55 : .88;
      const dusk:f32 = c==0 ? .47 : c==1 ? .19 : .14;
      const lantern:f32 = c==0 ? 5.5 : c==1 ? 2.3 : .36;
      const v:f32 = sky*ambient + sun*dusk + (lamps && m==5 ? lantern : 0);
      put(SOURCE,i,c,v);
      put(ENERGY,i,c,v);
    }
  }

  // Diffuse light transport. Empty space passes radiance on, solid voxels
  // absorb part of it and return a tint determined by their surface albedo.
  for(let pass=0;pass<7;pass++){
    for(let k=ROW+W+1;k<N-ROW-W-1;k++){
      const i=pass%2==0 ? k : N-1-k;
      if(i%W==0 || i%W==W-1 || i%ROW<W || i%ROW>=ROW-W) continue;
      const m=voxel(i);
      for(let c=0;c<3;c++){
        const incoming:f32 = (get(ENERGY,i+1,c)+get(ENERGY,i-1,c)
          +get(ENERGY,i-W,c)+get(ENERGY,i+W,c)+get(ENERGY,i-ROW,c)+get(ENERGY,i+ROW,c))/6;
        let reflectance:f32 = .42;
        if(m==2 || m==3) reflectance = c==1 ? .53 : .26;
        if(m==4) reflectance = c==0 ? .53 : c==1 ? .34 : .19;
        const direct = get(SOURCE,i,c);
        const v:f32 = m==0 ? direct*.28 + incoming*.74
          : m==5 && lamps ? direct + incoming*.25 : incoming*reflectance;
        put(ENERGY,i,c,v);
      }
    }
  }
  for(let i=0;i<N;i++) for(let c=0;c<3;c++){
    store<u8>(OUT+4*i+c, u8(min<f32>(255,get(ENERGY,i,c)*56)));
  }
}
