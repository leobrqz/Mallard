import { BufferGeometry, Float32BufferAttribute, Uint8BufferAttribute } from 'three';

// Geometry is authored with positive depth going into the screen.
const faces = [
  [1, 0, 0, 1, 5, 7, 3], [-1, 0, 0, 4, 0, 2, 6],
  [0, 1, 0, 2, 3, 7, 6], [0, -1, 0, 4, 5, 1, 0],
  [0, 0, -1, 0, 1, 3, 2], [0, 0, 1, 5, 4, 6, 7]
];
export class Boxes {
  constructor(fixed = false) { this.fixed = fixed; }
  positions = [];
  normals = [];
  paint = [];
  indices = [];
  shade = [];

  box(x, y, d, w, h, depth, color, kind = 0, mask = 63, occlusion) {
    // The eye moves only within the lake. Remove outward-facing polygons
    // that neither it nor the reflected camera can ever see.
    if (this.fixed) {
      if (x+w>5.5) mask &= ~1;
      if (x< -5.5) mask &= ~2;
      if (y+h>5.8) mask &= ~4;
      mask &= ~32;
    }
    const r = color >> 16, g = color >> 8 & 255, b = color & 255;
    for (let side = 0; side < 6; side++) {
      if (!(mask & (1 << side))) continue;
      const face = faces[side], start = this.positions.length / 3;
      for (let j = 3; j < 7; j++) {
        const p = face[j];
        this.positions.push(x + (p & 1 ? w : 0), y + (p & 2 ? h : 0), -d - (p & 4 ? depth : 0));
        this.normals.push(face[0], face[1], -face[2]);
        this.paint.push(r, g, b, kind);
        this.shade.push(occlusion ? occlusion(x,y,d,face,p) : 255);
      }
      this.indices.push(start, start+1, start+2, start, start+2, start+3);
    }
  }

  geometry() {
    const geo = new BufferGeometry();
    geo.setAttribute('position', new Float32BufferAttribute(this.positions, 3));
    geo.setAttribute('normal', new Float32BufferAttribute(this.normals, 3));
    geo.setAttribute('paint', new Uint8BufferAttribute(this.paint, 4));
    geo.setAttribute('shade', new Uint8BufferAttribute(this.shade, 1, true));
    geo.setIndex(this.indices);
    return geo;
  }
}

export function terrain(cells) {
  let state = 71236;
  const random = () => (state = Math.imul(1664525, state) + 1013904223 >>> 0) / 4294967296;
  const choose = colors => colors[Math.floor(random() * colors.length)];
  const world = new Boxes(true), box = world.box.bind(world);
  const colors = new Uint32Array(cells.length);
  const index = (x,y,d) => x+48+96*d+7680*y;
  function block(x,y,d,color,type) {
    if (x < -48 || x >= 48 || d < 0 || d >= 80 || y >= 32 || y < 0) return;
    const i = index(x,y,d);
    colors[i] = color;
    cells[i] = type;
  }
  const lights = [];
  function lamp(x,y,d,scale = 1) {
    const a = .22*scale;
    box(x-a,y-a*1.35,d-a,2*a,2.7*a,2*a,0xffd367,17);
    for (const s of [-1.6,1.35]) box(x-a*1.27,y+a*s,d-a*1.27,2.54*a,.4*a,2.54*a,0x442a31,4);
    for (const s of [-1,1]) box(x+s*a-.025,y-a*1.35,d-a-.025,.05,2.7*a,.05,0x884128,4);
    lights.push([x,y,d-.29,scale]);
  }

  // Hazy ridgelines and evergreen silhouettes beyond the simulated light volume.
  for (let layer = 0; layer < 4; layer++) {
    const dist = 94+layer*40;
    for(let x=-dist*1.3;x<dist*1.3;x+=2){
      const u=x/dist;
      const peak = Math.abs(u)*.29 + .006 + .009*layer
        + Math.sin(u*17+layer*4)*.024 + Math.cos(u*42+layer)*.013
        + Math.cos(u*7+layer*2)*.023 + random()*.009;
      const ridge = Math.max(3, Math.floor(peak * dist));
      const valley = Math.min(1,Math.abs(u)*3);
      const rise = .026*layer + .012*Math.sin(31*u+layer*3) + .006*Math.cos(73*u+layer);
      const h = Math.max(1,Math.floor(ridge*(.42+.48*valley)+rise*dist));
      const level = Math.round(Math.abs(u)*5+layer);
      box(x,-1,dist,2,h+1,4,0x283a5b,10,16);
      if (level>4 && ridge > dist*.24) box(x,h-1,dist-.2,2,1+random()*1.5,1,0xffbeb5,10,16);
      if (layer < 2) {
        const r = .42+random()*.89;
        for(let t=0;t<4;t++) {
          const w=(4-t)*.59;
          box(x+1-w*.5,h-.3+t*r,dist-.4,w,1.25*r,1,0x1e3748,10,16);
        }
      }
    }
  }

  const heightMap = new Int16Array(96*80);
  const trees = [];
  const stones = [0x777588,0x86818f,0x777986,0x625d77,0x7a747d];
  const grasses = [0x76ad42,0x80ad42,0x74a146,0x8cbc43];
  const leaves = [0x205f46,0x235742,0x286b50,0x1b523e,0x2d7254];
  function ground(x,d){
    if(d<8) return 0;
    const dist=Math.abs(x+.5);
    const edge = 9.5 + Math.sin(d*.29)*1.65 + Math.sin(d*.7+x)*.48
      + Math.max(0,d-33)*.113 - Math.max(0,d-63)*.81;
    if(d<15 && dist<8.9+Math.abs(d-9)*.92) return 0;
    if(d<15) return 1;
    if(d<21 && dist<11.8) return 0;
    if(x>0 && d<24 && x<19) return 0;
    if(d>46 && dist<12) {
      const distance = d - 54 + 4*Math.sin(x*.51) - 1.45*(12-dist);
      if(distance<0) return 0;
      return Math.max(1,Math.floor(.72+distance*.048+.67*Math.cos(.52*x+d*.16)));
    }
    if(x>=0 && d>=24 && d<=43 && x>=10 && x<=24) return d<27 ? 1 : 2;
    if(x<0 && d>=21 && d<=31 && x<=-10) {
      if(d<23) return 1;
      if(d<25) return 3;
      return Math.min(9, 7+Math.floor(Math.abs(x+13)*.47));
    }
    if(dist<edge) return 0;
    const bank = Math.max(0,dist-edge);
    const hill = Math.sin(d*.26+x*.085)+Math.sin(x*.4+d*.15)+Math.cos(x*.19+d*.53)*.43;
    return Math.max(1,Math.floor(1+bank*.41+hill*Math.min(1,bank*.25)
      + Math.max(0,d-37)*.055 + (x<0&&d>=30 ? 1.6 : 0)));
  }

  for(let d=8;d<80;d++) for(let x=-47;x<47;x++){
    if(Math.abs(x)>d*1.28+5) continue;
    const h=ground(x,d);
    if(h<=0) continue;
    heightMap[index(x,0,d)]=h;
    for(let y=0;y<h;y++){
      if(y===h-1) block(x,y,d,choose(grasses),3);
      else if(y===h-2 && random()<.65) block(x,y,d,0x91614b,4);
      else block(x,y,d,choose(stones),1);
    }
    const clearing = (x>=8 && x<=24 && d<=43) || (x<0 && d<=26 && x>=-18);
    if(!clearing && d>20 && d<74 && Math.abs(x)>10 && random()<.085 &&
        !trees.some(([a,,b])=>(a-x)**2+(b-d)**2<23)) {
      trees.push([x,h,d,4+Math.floor(random()*6)]);
    }
  }

  function pine(x,y,d,h) {
    const radius=h>11?3:2;
    for(let k=0;k<h;k++) block(x,y+k,d,0x694042,4);
    for(let k=0;k<h-1;k++){
      const r = k===0 ? 0 : Math.max(1,Math.min(radius,Math.ceil(k*.31))-(k%3===0?1:0));
      for(let a=-r;a<=r;a++) for(let b=-r;b<=r;b++){
        if (Math.abs(a)+Math.abs(b)>r*1.6+random() || (k>1 && a===0 && b===0)) continue;
        block(x+a,y+h-k,d+b,choose(leaves),2);
      }
    }
  }
  for(const t of trees) pine(...t);
  pine(-17,ground(-17,21),21,15);
  pine(-11,ground(-11,29),29,6);
  pine(24,ground(24,29),29,17);
  pine(11,ground(11,39),39,9);
  pine(-20,ground(-20,33),33,13);
  for(let x=-13;x<=14;x+=3) {
    if(Math.abs(x)<6) continue;
    const d=70-Math.floor(Math.abs(x)*.8)+Math.floor(2*Math.sin(x));
    pine(x,1,d,3+Math.floor(Math.abs(x)*.22+Math.cos(x*2.5)));
  }
  // Break up the sheer cliff with outcroppings and ledges.
  for(let d=24;d<39;d++) for(let x=-11;x<=-8;x++){
    const h=Math.round(1+Math.sin(d*.68+x)+(-8-x)*1.19+Math.cos(d*1.48)*.65);
    if (d<26 && x>-10) continue;
    for(let y=0;y<h;y++) {
      block(x,y,d,y===h-1 ? choose(grasses) : choose(stones),y===h-1 ? 3 : 1);
      heightMap[index(x,0,d)]=h;
    }
  }

  // Open the pool toward the lake so the lower cascade stays visible.
  for(let d=15;d<=18;d++) for(let x=-12;x>=-d+3;x--){
    const i=index(x,0,d);
    for(let y=0;y<heightMap[i];y++) block(x,y,d,0,0);
    heightMap[i]=0;
  }

  // Grass clumps, wildflowers and reeds along the near banks.
  for(let d=8;d<45;d++) for(let x=-32;x<32;x++){
    const h=heightMap[index(x,0,d)];
    if(!h || cells[index(x,h,d)] || (x>=9 && x<=22 && d>25 && d<39)
      || (x<=-11 && x>=-16 && d>=18 && d<=26)) continue;
    if(random()<.64){
      for(let i=0;i<4;i++) {
        const fx=x+random(), fz=d+random(), size=.14+random()*.43;
        box(fx,h-.055,fz,.0625,size,.0625,choose([0x9cce43,0x79a736,0xbad95e,0x469646]),9,23);
        if(random()<.115) {
          box(fx-.08,h+size-.12,fz-.06,.23,.19,.19,choose([0xff99cb,0xc9b3ff,0xffc541,0xfff3cf,0xf3738e]),9,23);
        }
      }
    }
  }

  // A three-tier spring cut into the cliff.
  for(let x=-15;x<-12;x++){
    for(let d=19;d<27;d++){
      const h= d<21 ? 0 : d<23 ? 1 : d<25 ? 3 : 7;
      for(let y=0;y<10;y++) {
        if (y>=h) block(x,y,d,0,0);
        else block(x,y,d,choose(stones),1);
      }
    }
  }
  for(const [d,y,h] of [[24.86,3,4.24],[22.86,1,2.24],[20.86,-.1,1.34]]){
    box(-15,y,d,3,h,2.15,0x53bfff,8,23);
  }

  // Pine beams and plaster, a cedar porch, stepped roof and stone chimney.
  const timber=0x744331, beam=0x532f2e, birch=0xf2be7d;
  for(let d=28;d<38;d++) for(let x=11;x<=20;x++){
    const outer=d===28 || d===37 || x===11 || x===20;
    if(outer) for(let y=2;y<=6;y++) {
      const post = (x===11 || x===20) && (d===28 || d===37);
      const pane = (y===4 || y===5) && ((d===28 && [12,13,18,19].includes(x))
        || ((x===11 || x===20) && [30,31,34,35].includes(d)));
      const color=pane?0xffc250:post || y===6?beam:y===2?0x887a79:birch;
      block(x,y,d,color,pane?5:post||y===6?4:1);
    }
    if(d===28 || d===37){
      const rise=Math.min(x-11,20-x);
      for(let y=7;y<=7+rise;y++) {
        const pane = (x===15 || x===16) && (y===8 || y===9);
        block(x,y,d,pane?0xffbb43:timber,pane?5:4);
      }
    }
  }
  for(let x=9;x<23;x++) {
    const y = 8 + Math.min(x-11,20-x);
    for(let d=26;d<40;d++) block(x,y,d,0x5f4352,1);
    box(x-.04,y+.94,25.93,1.08,.16,14.16,0x855446,7);
    box(x,y,25.8,1,1,.22,0x814734,16);
    box(x-.04,y-.09,25.76,1.08,.12,.36,0x492e32,7);
    for(let d=26;d<40;d+=.67) box(x-.03,y+.04,d,1.06,.88,.61,choose([0x433343,0x543b4b,0x633e43]),7);
  }
  for(let y=9;y<=15;y++) block(18,y,34,0x937674,1);
  box(17.8,15.8,33.8,1.4,.4,1.4,0x5f515e,1);
  for(const x of [12,18,15]){
    const y=x===15?8:4;
    for(const offset of [0,.94,1.9]){
      box(x+offset,y,27.88,.11,2,.15,beam,4);
      box(x,y+offset,27.87,2,.115,.16,beam,4);
    }
    box(x-.22,y-.18,27.56,2.44,.22,.5,timber,4);
    lights.push([x+1,y+1,27.55,2.4]);
  }
  for(const d of [30,34]) for(const n of [0,1,2]){
    box(10.91,4,d+n,.15,2,.12,beam,4);
    box(10.91,4+n,d,.15,.1,2,beam,4);
  }
  for(const x of [11,14,17,20]){
    box(x+.12,2,27.64,.72,5,.55,beam,4);
    box(x+.03,2,27.55,.9,.9,.78,0x998985,1);
  }
  for(let n=0;n<4;n++) box(11,3+n*.5,27.97,10,.045,.08,timber,4);
  box(15,2.27,27.77,2,3.66,.22,beam,4);
  box(15.16,2.35,27.65,1.68,3.35,.17,0xba6737,4);
  box(15.38,4.17,27.6,1.24,1.13,.12,0xffc554,5);
  box(15.93,4.17,27.52,.12,1.13,.12,beam);
  box(16.46,3.6,27.45,.15,.15,.15,0xffb943);
  box(10.62,6.24,25.7,10.76,.46,2.4,beam,4);
  for (const x of [11.15,20.32]) {
    box(x,2,26,.52,4.5,.52,timber,4);
    box(x-.18,5.68,25.89,.92,.56,.81,beam,4);
  }
  for(const x of [11.45,19.94]){
    lamp(x,5.35,26.07,1.15);
    box(x-.05,5.65,26,.1,.62,.1,beam);
  }
  for(let i=0;i<6;i++) box(10.5,2,25+i*.5,11,.38,.475,timber,4);
  for(let i=0;i<5;i++) box(14.45,.48+i*.4,21.55+i*.7,3.1,.33,.75,0xb0744c,4);

  // Pier with staggered boards, posts and lanterns.
  for(let i=0;i<23;i++){
    box(6.5+i*.5,.29,18+random()*.08,.478,.28,4,choose([0xa55c38,0xb5714d,0x905035]),4);
  }
  for(const x of [6.56,9.96,13.33,16.9]) for(const d of [18.17,21.42]){
    box(x,-.3,d,.42,1.22,.42,beam,4);
    box(x-.04,.84,d-.04,.5,.15,.5,0xbe8954,4);
  }
  {
    const x=6.78;
    box(x-.115,.9,21.5,.23,2.92,.23,beam,4);
    box(x-1.16,3.67,21.4,1.33,.18,.27,timber,4);
    box(x-.89,3.1,21.53,.07,.61,.07,beam);
    lamp(x-.86,2.9,21.53,1.24);
  }
  lamp(13.54,1.37,21.63,1.02);
  lamp(17.11,1.38,18.39,1.08);
  for(let i=0;i<90;i++){
    const d=8+random()*4;
    const x=(i%2 ? 1 : -1)*(d+2.5)*(.69+random()*.2);
    const h=.52+random()*1.25;
    box(x,-.1,d,.069,h,.065,choose([0x2b733c,0x529a44,0x659541]),9);
    if(i%6===0) box(x-.026,h-.36,d-.03,.126,.42,.12,0xad5d39,4);
  }
  const pads = [[-5,12],[5,13],[4,12],[-4.4,11.3],[-6.3,10],[7,10],[8,15],[5.4,10.8],[-7.1,16]];
  for(const [x,d] of pads) {
    box(x,.034,d,.78,.04,.64,0x459959,3);
    box(x+.13,.033,d-.1,.48,.04,.86,0x459959,3);
    if(random()<.52) box(x+.25,.075,d+.16,.26,.15,.26,0xff9db7,9);
  }

  // Each drifting leaf fits inside one cell, whose center seeds its motion.
  for(const [x,y,d] of [[-15,13,19],[-11,10,26],[21,14,26],[11,12,37],[-19,16,30]]) {
    for(let j=0;j<12;j++){
      box(x+j%4-1.625,y-Math.floor(j/4)+.375,d+.5,.25,.25,.02,
        choose([0x728745,0x488757,0x498168,0x988051]),15,16);
    }
  }

  // Break up the exposed bank with low spruce stands on the far shore.
  for(let x=-12;x<12;x++){
    const d=72+Math.floor(random()*5);
    const h=heightMap[index(x,0,d)];
    const size=.45+random()*.7;
    if(!h || Math.abs(x)<2) continue;
    for(let k=0;k<4;k++){
      const w=(4-k)*.6*size;
      box(x+.5-w*.5,h-.15+k*size,d,w,size*1.1,1,0x215749,18,23);
    }
  }

  // Sample the three voxels meeting each corner just outside the face.
  function density(i) {
    return cells[i]===2 ? .44 : cells[i] && cells[i]!==5 ? 1 : 0;
  }
  function occlusion(x,y,d,face,p) {
    const outside=index(x,y,d)+face[0]+7680*face[1]+96*face[2];
    const vertical=p&2 ? 7680 : -7680;
    const u=face[0] ? vertical : p&1 ? 1 : -1;
    const v=face[2] ? vertical : p&4 ? 96 : -96;
    const a=density(outside+u), b=density(outside+v);
    return 255-40*(a+b+(a*b===1 ? 1 : density(outside+u+v)));
  }

  // Mesh only exposed faces. The back faces never face the camera or its mirror.
  for(let y=0;y<32;y++) for(let d=0;d<80;d++) for(let x=-48;x<48;x++){
    const i=index(x,y,d), type=cells[i];
    if(!type) continue;
    let mask=0;
    if ((!cells[i+1] || (cells[i+1]===2 && type!==2))) mask|=1;
    if ((!cells[i-1] || (cells[i-1]===2 && type!==2))) mask|=2;
    if ((!cells[i+7680] || (cells[i+7680]===2 && type!==2))) mask|=4;
    if (y>0 && (!cells[i-7680] || (cells[i-7680]===2 && type!==2))) mask|=8;
    if ((!cells[i-96] || (cells[i-96]===2 && (type!==2 || !cells[i-192])))) mask|=16;
    const tile = colors[i]===0x5f4352 ? 7 : colors[i]===0x694042 ? 12 : colors[i]===0x91614b ? 13 :
      colors[i]===0x937674 ? 14 : type;
    if (mask) box(x,y,d,1,1,1,colors[i],tile,mask,occlusion);
  }
  for(const [x,y,d] of lights) cells[index(Math.floor(x),Math.floor(y),Math.floor(d))]=5;
  return { geometry:world.geometry(), lights };
}
