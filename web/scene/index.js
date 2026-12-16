import {
  WebGLRenderer, Scene, Mesh, DataTexture, Data3DTexture, WebGLRenderTarget, Group,
  RedFormat, LinearFilter, Vector2, Vector3, PlaneGeometry, PerspectiveCamera,
  ShaderMaterial, Points, Float32BufferAttribute, BufferGeometry, AdditiveBlending
} from 'three';
import wasm from './light.wasm';
import { Boxes, terrain } from './terrain.js';
import * as shader from './shaders.js';
import { blockTexture, loadDefaults } from './pack.js';

function buildDuck(material) {
  const body = new Boxes(), head = new Boxes();
  const cube = (model,x,y,z,w,h,d,color) => model.box(x,y,z,w,h,d,color,11);
  cube(body,-.55,-.12,-.24,1.04,.42,.48,0xffe9b6);
  cube(body,-.69,.18,-.21,.22,.2,.42,0xfff6dc);
  cube(body,.15,.02,-.26,.38,.36,.52,0x98422b);
  cube(body,.18,.35,-.22,.34,.1,.44,0xfffeed);
  for(const z of [-.29,.22]) {
    cube(body,-.44,.1,z,.63,.21,.07,0xc1b59c);
    cube(body,-.37,.09,z-.01,.34,.06,.1,0x333877);
  }
  cube(head,-.24,0,-.24,.49,.47,.48,0x079363);
  cube(head,-.2,.46,-.2,.42,.05,.4,0x32cc87);
  for(const z of [-.251,.239]) cube(head,.07,.24,z,.096,.1,.015,0x071125);
  cube(head,.235,.08,-.15,.25,.11,.30,0xffac21);
  const duck=new Group();
  const face=new Mesh(head.geometry(),material);
  face.position.set(.36,.43,0);
  duck.add(new Mesh(body.geometry(),material), face);
  return { duck, face };
}

function particles(lights, uniforms) {
  const points=[], params=[];
  function add(x,y,d,kind,size,phase) {
    points.push(x,y,-d);
    params.push(kind,size,phase);
  }
  for(const [x,y,d,size] of lights) add(x,y,d,0,size*3.2,x);
  for(let i=0;i<75;i++) {
    const d=10+Math.random()*25;
    add((i%2?1:-1)*(.32+Math.random()*.44)*d,.8+Math.random()*6,d,1,.51+Math.random()*.59,i*32.23);
  }
  for(let i=0;i<10;i++) add(18.45,16.12,34,2,.46+i*.015,i*.1);
  for(const [d,y] of [[20.73,.07],[22.73,1.28],[24.73,3.28]]){
    for(let i=0;i<38;i++) add(-15+Math.random()*3,y,d,3,.05+Math.random()*.08,i*5.47+d);
    for(let i=0;i<32;i++) add(-15+Math.random()*3,y,d,5,.08+Math.random()*.11,i*2.4+d);
  }
  for(let i=0;i<96;i++) add(0,0,0,4,.19,i*2.39996);
  const geo=new BufferGeometry();
  geo.setAttribute('position',new Float32BufferAttribute(points,3));
  geo.setAttribute('effects',new Float32BufferAttribute(params,3));
  const mat=new ShaderMaterial({
    uniforms,transparent:true,depthWrite:false,blending:AdditiveBlending,
    vertexShader:`
      uniform float clock,focus,lamps,fallTime,daylight;
      uniform vec3 burst;
      uniform float burstTime;
      uniform vec2 viewport;
      attribute vec3 effects;
      varying float power;
      flat varying int mode;
      void main() {
        float t=clock, s=effects.z, size=effects.y;
        mode=int(effects.x);
        vec3 p=position;
        power=.83+.06*sin(t*4.+s);
        if(mode==0) power*=lamps;
        if(mode==1){
          p+=vec3(.67*cos(t*.4+s),.6*sin(t*.78+s),.6*sin(t*.6+s));
          power=pow(.5+.5*sin(t*1.6+s),2.);
        }else if(mode==2) {
          float rise=fract(s+clock*.147);
          p.y+=rise*5.;
          p.x+=rise*rise*3.+sin(s*51.+t)*.32;
          size*=1.+2.1*rise;
          power=.19*(1.-rise);
        }else if(mode==3){
          float f=fract(s+clock*1.31);
          p+=vec3(sin(s)*f,3.*f*(1.-f),f);
          power=.42*(1.-f);
        }else if(mode==5){
          float f=(t-fallTime-(7.-p.y)*.105-fract(s)*.19)*.93;
          if(f<0. || f>1.) { gl_Position=vec4(2.,2.,2.,1.); return; }
          p+=vec3(2.6*sin(s)*f,(5.+6.*fract(s*7.))*f*(1.-f),f*(2.+cos(s)));
          power=1.-smoothstep(.45,1.,f);
        }else if(mode==4){
          float age=clamp(t-burstTime,0.,1.6);
          float r=(1.-exp(-age*2.5))*(1.6+fract(s*17.)*3.4);
          p=burst+vec3(cos(s)*r,sin(s)*r-age*age*1.85,sin(3.*s)*r*.4);
          power=1.-smoothstep(.4,1.58,age);
          if(power==0.) { gl_Position=vec4(2.,2.,2.,1.); return; }
        }
        if(mode==1) power*=1.-daylight;
        vec4 mv=modelViewMatrix*vec4(p,1.);
        gl_Position=projectionMatrix*mv;
        gl_PointSize=max(1.,size*focus*viewport.y/-mv.z);
      }
    `,
    fragmentShader:`
      varying float power;
      flat varying int mode;
      void main(){
        vec2 p=gl_PointCoord-.5;
        float r=length(p);
        float g=pow(max(0.,1.-2.*r),3.);
        vec3 c=vec3(1.,.36,.045);
        float a=g;
        if(mode==1){ c=vec3(1.,.82,.21); a=g*.61+step(max(abs(p.x),abs(p.y)),.063); }
        if(mode==2){c=vec3(.83,.67,.87);a=.8;}
        if(mode==3 || mode==5){c=vec3(.42,.62,.88);a=.72;}
        if(mode==4){c=vec3(1.,.48+.46*power,.19+.64*(1.-power));a=.8;}
        gl_FragColor=vec4(c,power*a);
      }
    `
  });
  return new Points(geo,mat);
}

function createLake(canvas, button) {
  const renderer=new WebGLRenderer({canvas, antialias:false, alpha:false, powerPreference:'low-power'});
  renderer.debug.onShaderError=(_gl,_program,vs,fs)=>{
    throw new Error(_gl.getShaderInfoLog(vs)+' '+_gl.getShaderInfoLog(fs));
  };
  const scene=new Scene();
  const camera=new PerspectiveCamera(50,1,.18,380);
  const reflection=new WebGLRenderTarget(1,1);
  const {memory,bake}=new WebAssembly.Instance(new WebAssembly.Module(wasm)).exports;
  const count=96*80*32;
  const {geometry,lights}=terrain(new Uint8Array(memory.buffer,65536,count));
  // Blend the two light bakes so switching the lamps also removes their bounce.
  function lightMap(lit) {
    bake(lit);
    const pixels=new Uint8Array(memory.buffer,65536+count,count*4);
    const field=new Data3DTexture(pixels.slice(),96,80,32);
    field.minFilter=field.magFilter=LinearFilter;
    field.needsUpdate=true;
    return field;
  }
  const grain=new DataTexture(Uint8Array.from({length:128*128},()=>Math.random()*256),128,128,RedFormat);
  grain.needsUpdate=true;
  const uniforms={
    clock:{value:0}, horizon:{value:.68}, focus:{value:1}, night:{value:0},
    sunPos:{value:new Vector2()}, moonPos:{value:new Vector2()}, daylight:{value:0}, dawn:{value:0},
    tiles:{value:blockTexture()}, lamps:{value:1}, burst:{value:new Vector3()},
    fallTime:{value:-10}, burstTime:{value:-10}, splash:{value:new Vector3(0,0,-10)},
    viewport:{value:new Vector2()}, eye:{value:camera.position},
    duckPos:{value:new Vector2()}, landing:{value:new Vector3(0,0,-10)}, grain:{value:grain},
    reflection:{value:reflection.texture},lightField:{value:lightMap(false)},litField:{value:lightMap(true)}
  };
  const sky=new Mesh(new PlaneGeometry(2,2),new ShaderMaterial({
    uniforms,vertexShader:shader.screen,fragmentShader:shader.sky,depthWrite:false
  }));
  sky.frustumCulled=false;
  // Draw the expensive procedural sky only where opaque geometry left holes.
  sky.renderOrder=100;
  const material=new ShaderMaterial({uniforms,vertexShader:shader.solidVertex,fragmentShader:shader.solid});
  const {duck,face}=buildDuck(material);
  // Concentrate vertices around the duck and the clickable foreground.
  const surface=new PlaneGeometry(2,2,192,160);
  const grid=surface.attributes.position;
  for(let i=0;i<grid.count;i++){
    const x=grid.getX(i), z=(1+grid.getY(i))*.5;
    grid.setXY(i,18*x+162*x**7,32*z+188*z**8-4);
  }
  const lake=new Mesh(surface,new ShaderMaterial({
    uniforms,vertexShader:shader.waterVertex,fragmentShader:shader.water
  }));
  lake.rotation.x=-Math.PI/2;
  scene.add(sky,new Mesh(geometry,material),duck,lake,particles(lights,uniforms));

  let width,height,portrait,aspect,focal;
  let cheapMirror=false,lastReflection=-1;
  function resize(quality=1) {
    width=canvas.clientWidth;
    height=canvas.clientHeight;
    aspect=width/height;
    portrait=aspect<.91;
    const scale=Math.min(devicePixelRatio,1.8,Math.sqrt(2200000/(width*height)))*quality;
    cheapMirror=quality<.75;
    lastReflection=-1;
    renderer.setSize(Math.round(width*scale),Math.round(height*scale),false);
    reflection.setSize(Math.ceil(canvas.width*.52),Math.ceil(canvas.height*.52));
    focal=Math.min(aspect*.61,1.26);
    uniforms.horizon.value=portrait ? .767 : .706;
    camera.aspect=aspect;
  }
  const pos=new Vector3();
  let jump=-10;
  let airborne=false;
  let lampOverride=null;
  let previousMinutes;
  function draw(time,dx,dy,zoom,minutes) {
    const t=uniforms.clock.value=time;
    const f=uniforms.focus.value=focal*zoom;
    // Opposite arcs meet below the skyline. Keep their apex in frame on tall screens.
    const angle=(minutes-360)*Math.PI/720;
    const elevation=Math.sin(angle), eastWest=-Math.cos(angle);
    const x=eastWest*.225;
    const apex=Math.max(.126,80/height)+(zoom-1)*1.16;
    const skyline=.19;
    const y=elevation*(uniforms.horizon.value-apex-skyline)/f;
    uniforms.sunPos.value.set(x,skyline/f+y);
    uniforms.moonPos.value.set(-x,skyline/f-y);
    const ramp=(v)=>Math.min(1,Math.max(0,v));
    const smooth=v=>v*v*(3-2*v);
    uniforms.night.value=smooth(ramp((.015-elevation)/.32));
    uniforms.daylight.value=smooth(ramp((elevation-.11)/.57));
    if(Math.abs(minutes-previousMinutes)>1) lampOverride=null;
    previousMinutes=minutes;
    uniforms.lamps.value=lampOverride ?? 1-uniforms.daylight.value;
    uniforms.dawn.value=smooth(ramp(.5-eastWest));
    camera.fov=360/Math.PI*Math.atan(.5/f);
    camera.position.set(.6*Math.sin(t*.16)+dx,
      (portrait ? 3.85 : 3.06)+Math.cos(t*.31)*.095+dy,
      Math.cos(t*.115)*.68+2.38);
    camera.updateProjectionMatrix();
    camera.projectionMatrix.elements[9]=uniforms.horizon.value*2-1;
    camera.projectionMatrixInverse.copy(camera.projectionMatrix).invert();

    const phase=t*.12-1.1;
    const dist=portrait?7.4:16.8;
    const leap=Math.max(0,1-Math.pow((time-jump)*3.3-1,2));
    const swim=portrait ? 1.13 : 1.28;
    duck.scale.setScalar(swim);
    duck.position.set(Math.sin(phase)*dist*.21,.045+.02*Math.sin(t*3)+leap*.7,-dist+.5*Math.sin(t*.3));
    duck.rotation.y=Math.PI/2-Math.atan(Math.cos(phase)*5.);
    duck.rotation.z=.042*Math.sin(t*3.)+leap*.2;
    face.rotation.y=.17*Math.sin(t*1.06);
    face.rotation.z=.075*Math.sin(t*2.)-.32*Math.pow(Math.max(0,Math.cos(t*.67)),12.);
    uniforms.duckPos.value.set(duck.position.x,duck.position.z);
    if(airborne && time-jump>=2/3.3){
      uniforms.landing.value.set(duck.position.x,duck.position.z,time);
      airborne=false;
    }

    // Mirror the eye about y=0. The surface shader flips the reflected view
    // about the off-centre horizon, then perturbs it with wave normals.
    if (lastReflection===time || time-lastReflection >= (cheapMirror ? .12 : .032)) {
      lake.visible=false;
      camera.position.y*=-1;
      uniforms.viewport.value.set(reflection.width,reflection.height);
      renderer.setRenderTarget(reflection);
      renderer.render(scene,camera);
      camera.position.y*=-1;
      lake.visible=true;
      lastReflection=time;
    }
    renderer.setRenderTarget(null);
    uniforms.viewport.value.set(canvas.width,canvas.height);
    renderer.render(scene,camera);
    pos.copy(duck.position);
    pos.y+=swim*.45;
    pos.project(camera);
    const b=canvas.offsetLeft+(1+pos.x)*width*.5;
    button.style.transform='translate('+b+'px,'+((1-pos.y)*height*.5)+'px) translate(-50%,-50%)';
    button.style.visibility=Math.abs(pos.y)>.98 || Math.abs(pos.x)>.99 ? 'hidden' : '';
  }
  function interact(u,v,key,still=false) {
    if(key==='w') v=uniforms.horizon.value+.12;
    if(key==='s') v=.32;
    const eye=camera.position;
    const dx=(u-.5)*aspect/uniforms.focus.value;
    const dy=(uniforms.horizon.value-v)/uniforms.focus.value;
    const at=(depth)=>[eye.x+dx*(depth+eye.z),eye.y+dy*(depth+eye.z)];
    const [x,y]=at(28);
    const time=uniforms.clock.value-(still ? .42 : 0);
    const [fx,fy]=at(23);
    if(key==='f' || (!key && fx>-16.7 && fx< -10.8 && fy>-.5 && fy<7.6)){
      uniforms.fallTime.value=time-(still ? .54 : 0);
    } else if(key==='c' || (!key && x>10 && x<22 && y>1 && y<13)){
      lampOverride=lampOverride===null ? Number(uniforms.lamps.value<.5) : null;
    } else if(dy<0){
      const distance=-eye.y/dy;
      uniforms.splash.value.set(eye.x+dx*distance,eye.z-distance,time);
    } else {
      uniforms.burst.value.set(...at(48),-48);
      uniforms.burstTime.value=time;
    }
    lastReflection=-1;
  }
  const ready=loadDefaults(uniforms.tiles.value);
  function leap(){
    jump=uniforms.clock.value;
    airborne=true;
    uniforms.splash.value.set(duck.position.x,duck.position.z,jump);
  }
  return {resize,draw,interact,ready,leap};
}
window.createMallardLake=createLake;
