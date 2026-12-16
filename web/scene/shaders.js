// Colors here are display-referred, including the reflection target.
export const common = /* glsl */ `
uniform float clock, horizon, focus, night, fallTime;
uniform float daylight, dawn;
uniform vec2 sunPos, moonPos;
uniform vec2 viewport;
uniform vec3 eye;
uniform sampler2D grain;
float noise2(vec2 st) {
  return texture2D(grain, (mod(floor(st),128.)+.5)/128.).r;
}
vec3 skyColor(float e) {
  vec3 c = mix(vec3(1.,.53,.30),vec3(1.,.42,.57),smoothstep(.022,.09,e));
  c = mix(c, vec3(.38,.35,.95),smoothstep(.06,.23,e));
  c = mix(c, vec3(.075,.19,.73),smoothstep(.17,.41,e));
  c=mix(c,vec3(.018,.045,.28),smoothstep(.32,.88,e));
  c=mix(c,vec3(.99,.68,.56),dawn*.36*(1.-smoothstep(.04,.3,e)));
  vec3 blue=mix(vec3(.72,.90,1.),vec3(.16,.54,.92),smoothstep(.0,.37,e));
  blue=mix(blue,vec3(.027,.19,.61),smoothstep(.22,.75,e));
  c=mix(c,blue,daylight);
  return mix(c,mix(vec3(.075,.33,.63),vec3(.006,.014,.105),smoothstep(.0,.47,e)),night);
}
`;

export const screen = /* glsl */ `
void main() { gl_Position = vec4(position.xy, 1.,1.); }
`;

export const sky = common + /* glsl */ `
float clouds(vec2 p) {
  vec2 f = smoothstep(vec2(.0),vec2(1.),fract(p));
  return mix(mix(noise2(p),noise2(p+vec2(1,0)),f.x),
             mix(noise2(p+vec2(0,1)),noise2(p+1.),f.x),f.y);
}
void main() {
  vec2 uv = gl_FragCoord.xy/viewport;
  vec2 dir = (uv-vec2(.5,1.-horizon))*vec2(viewport.x/viewport.y,1.) / focus;
  float e=dir.y;
  vec3 c = skyColor(e);
  vec2 sun = dir-sunPos;
  float size=.028/max(.52,focus);
  c += mix(vec3(.49,.43,.10),vec3(.56,.48,.28),daylight)
    *exp(-length(sun*mix(vec2(3.,9.),vec2(13.),daylight)))*(1.-night);
  c = mix(c,vec3(1.,.985,.78),(1.-night)*(1.-smoothstep(size-.001,size,max(abs(sun.x),abs(sun.y)))));
  vec2 moon=dir-moonPos;
  c+=night*vec3(.31,.72,.95)*exp(-length(moon)*19.);
  float crater=noise2(floor(moon/size*4.));
  c=mix(c,vec3(.92,.97,1.)-.12*step(.78,crater),night*step(max(abs(moon.x),abs(moon.y)),size));
  // A sparse pixel starfield, with occasional cross-shaped glints.
  vec2 p = dir * 45.;
  float seed=noise2(p);
  vec2 f=abs(fract(p)-.5);
  float sparkle=.55+.4*sin(clock*(1.+seed)+seed*781.);
  float starlight=(smoothstep(.12,.4,e)+night*.56)*(1.-daylight)*smoothstep(size*1.45,size*2.,length(moon)+1.-night);
  float point=step(max(f.x,f.y),.03+.027*seed);
  if(seed>.983) point+=step(min(f.x,f.y),.021)*step(max(f.x,f.y),.21);
  c+=step(.82,seed)*starlight*sparkle*point*vec3(.79,.88,1.);
  float phase = mod(clock+8.,17.);
  vec2 trail=dir-vec2(.39-phase*.38,.61-phase*.21);
  float streak=smoothstep(.0,.16,phase)*(1.-smoothstep(.5,1.1,phase));
  c+=(1.-daylight)*streak*exp(-abs(trail.y-trail.x*.553)*720.)*step(0.,trail.x)*exp(-trail.x*22.);
  // Stepped strata, parallax and sunlit undersides.
  if(e > .01 && e < .64) {
    vec2 uvCloud=vec2(dir.x+clock*(.009+.022*e), e);
    uvCloud= floor(uvCloud*vec2(125.,185.))/vec2(125.,185.);
    vec2 q=uvCloud*vec2(5.,27.)+vec2(0.,1.);
    float n=clouds(q)+.24*clouds(q*3.5)+.10*clouds(q*8.);
    float edge=.68+.23*smoothstep(.18,.46,e)+.32*(1.-smoothstep(.09,.45,abs(dir.x)));
    if(n>edge){
      vec3 base=mix(vec3(.86,.33,.56),vec3(.13,.15,.53),smoothstep(.05,.4,e));
      vec3 rim=mix(vec3(1.,.70,.44),vec3(.78,.37,.68),smoothstep(.06,.35,e));
      float bright=step(clouds(q-vec2(0.,.19))+.24*clouds(q*3.5-vec2(0.,.62)),edge-.08);
      base=mix(base,vec3(.74,.84,.98),daylight);
      rim=mix(rim,vec3(.99,.99,1.),daylight);
      vec3 cloud=mix(base,rim,bright)*mix(vec3(1.),vec3(.09,.38,.58),night);
      c=mix(c,cloud,(.86-.6*smoothstep(.25,.55,e))*smoothstep(.04,.15,length(sun)));
    }
  }
  // A small flock banks across the valley, fading into the dusk.
  float passage=mod(clock+4.,38.);
  if(e<.34 && passage<19. && night<.99){
    for(int i=0;i<5;i++){
      float j=float(i);
      float trailX=abs(j-2.)*.036;
      vec2 bird=dir-vec2(passage*.052-.48-trailX,.125+j*.012+.018*sin(j+clock*.46));
      float wing=abs(bird.x);
      float flap=.54*sin(j*2.7+clock*5.1);
      float silhouette=(1.-smoothstep(.0007,.0019,abs(bird.y-wing*flap+wing*wing*15.)))*step(wing,.0085);
      c=mix(c,vec3(.16,.115,.33),silhouette*.85*(1.-night));
    }
  }
  gl_FragColor=vec4(c,1.);
}
`;

export const solidVertex = /* glsl */ `
uniform float clock;
attribute vec4 paint;
attribute float shade;
varying float ao;
varying vec3 vPos, vNormal, vColor, local;
flat varying int kind;
void main() {
  vec4 point = modelMatrix*vec4(position,1.);
  kind=int(paint.a+.5);
  ao=shade;
  if(kind==15){
    vec3 center=floor(position)+.5;
    float seed=dot(center,vec3(3.91,7.31,1.73));
    float f=fract(seed+clock*(.099+.028*sin(seed)));
    float spin=seed+clock*3.2;
    vec3 q=(position-center)*smoothstep(0.,.08,f)*(1.-smoothstep(.87,1.,f));
    q.xy=mat2(cos(spin),sin(spin),-sin(spin),cos(spin))*q.xy;
    q.x*=.23+.77*abs(sin(spin*.67));
    point.xyz=center+q+vec3(-sign(center.x)*f*3.+sin(spin*.52),-f*center.y+.24*sin(spin),3.*f);
  }
  if (kind==9) point.x+=sin(point.x*1.5+point.z*.4+clock*2.)*fract(point.y)*.15;
  vPos=point.xyz;
  vNormal=mat3(modelMatrix)*normal;
  local=position;
  vColor=paint.rgb/255.;
  gl_Position=projectionMatrix*viewMatrix*point;
}
`;

export const solid = common + /* glsl */ `
precision highp sampler3D;
uniform sampler3D lightField, litField;
uniform highp sampler2DArray tiles;
varying float ao;
uniform float lamps;
varying vec3 vPos, vNormal, vColor, local;
flat varying int kind;
void main() {
  vec3 n=normalize(vNormal);
  vec3 p=vPos;
  vec2 uv=abs(n.y)>.5 ? local.xz : vec2(abs(n.x)>.5 ? local.z:local.x,local.y);
  float d=length(p-eye);
  float e=(p.y-eye.y)/max(1.,-p.z+eye.z);
  vec3 col=vColor;
  if(kind==10){
    float haze=clamp((-p.z-90.)/135.,0.,1.);
    col=mix(col*vec3(.62,.51,1.)+vec3(.06,.038,.14),vec3(.69,.39,.70),haze);
    col=mix(col,vec3(.975,.52,.53),.61*exp(-max(e,0.)*11.));
    col+=vec3(.53,.30,.09)*exp(-length((vec2(p.x/d,e)-sunPos)*vec2(11.,29.)));
    vec3 ridge=mix(vec3(.105,.28,.37),vec3(.55,.73,.90),haze);
    ridge+=vec3(.08,.11,.13)*exp(-max(e,0.)*16.);
    ridge+=.07*(vColor-.2)+.026*noise2(floor(p.xy*.65));
    col=mix(col,ridge,daylight);
    gl_FragColor=vec4(mix(col,vec3(.048,.11,.32)+haze*vec3(.09,.18,.21),night),1.);
    return;
  }
  vec2 pixel=floor(uv*16.);
  float pix=noise2(pixel);
  float rough=noise2(pixel*.4);
  float tex=.77+.23*pix+.23*rough;
  bool side=abs(n.y)<.6;
  int layer=-1;
  if(kind==3) {
    layer=side ? 3 : 2;
    if(side && fract(p.y)<.75+.063*floor(noise2(vec2(pixel.x,floor(p.y)))*3.)) col=vec3(.53,.31,.24);
    else col*=1.18;
  }
  if(kind==4 || kind==7) {
    layer=7;
    float row=mod(pixel.y,4.);
    tex=.76+.31*noise2(pixel*vec2(.19,1.))+.15*pix;
    if(row==0. || mod(pixel.x+8.*floor(pixel.y/4.),16.)==0.) tex*=.64;
    else if(row==3.) tex*=1.13;
  }
  if(kind==12){
    layer=side ? 5 : 6;
    tex=.58+.55*noise2(pixel*vec2(1.,.14))+.23*pix;
  }
  if(kind==13) layer=1;
  if(kind==14) layer=9;
  if(kind==16) layer=abs(n.z)>.5 ? 6 : 5;
  if(kind==2){layer=4;tex*=.54+.56*step(.36,noise2(pixel*.65));}
  if(kind==1 && vColor.r<.7){layer=0;tex*=.83+.25*step(.35,rough);}
  if(layer>=0) {
    vec4 tile=texture(tiles,vec3(uv.x,-uv.y,float(layer)));
    if(layer==4 && tile.a<.5) discard;
    if(layer==2 || layer==4) tile.rgb*=vColor*1.65;
    col=mix(col*tex,tile.rgb,tile.a);
    tex=1.;
  }
  if(kind==0 || kind==11) tex=1.;
  float sun=max(0.,dot(n,normalize(vec3(sunPos.x*2.,sunPos.y+.18,-1.))));
  float lightSide=.76+n.y*.29+n.x*.105;
  vec3 sampleAt=p+n*.54;
  vec3 cell=vec3(sampleAt.x+48.,-sampleAt.z,sampleAt.y)/vec3(96.,80.,32.);
  vec4 gi=texture(lightField,cell);
  if(lamps>0.) gi=mix(gi,texture(litField,cell),lamps);
  vec3 incident=gi.rgb*4.55;
  vec3 illumination=vec3(.10,.13,.27)+incident*lightSide*1.13;
  illumination+=mix(vec3(1.,.49,.21),vec3(1.,.93,.78),daylight)*sun*gi.a*1.5*(1.-night);
  illumination+=daylight*(vec3(.36,.46,.43)+.26*n.y);
  col*=tex*illumination*ao;
  if(kind==7) col*=vec3(.67,.70,.79);
  if(kind==15){
    // Sample the hanging cluster in the bottom right of the spruce overlay.
    vec2 leafUV=(fract(local.xy)-.375)*4.;
    vec4 leaf=textureLod(tiles,vec3((vec2(9.,15.)+leafUV*vec2(5.,-6.))/16.,8.),0.);
    if(leaf.a<.5) discard;
    col=vColor*(.48+.76*leaf.r)*(.83+.13*sin(clock*4.+p.y));
  }
  col+=smoothstep(.9,2.8,incident.r)*vec3(.32,.088,.009);
  if(kind==5 || kind==17){
    vec3 glow=mix(vColor,vec3(1.,1.,.81),.56*fract(p.y)+.19*pix+.05*sin(clock*4.));
    float glint=step(.86,fract((pixel.x-pixel.y)*.055));
    vec3 glass=mix(vec3(.055,.095,.18),vec3(.16,.31,.43),daylight);
    glass+=(.025*pix+.085*glint+.065*fract(p.y))*(.35+.65*daylight);
    if(kind==17) glass=vec3(.32,.22,.14)*(.65+.45*daylight+.15*pix);
    col=mix(glass,glow,lamps);
  }
  if(kind==8) {
    float bottom=-p.z<22. ? 0. : (-p.z<24. ? 1. : 3.);
    float rush=1.-smoothstep(.05,.66,abs(clock-fallTime-(7.-p.y)*.105));
    float lane=noise2(vec2(pixel.x,13.));
    float along=(side?p.y:-p.z)+clock*(2.7+lane*.75);
    float streak=noise2(vec2(pixel.x,along*1.6));
    float sheet=noise2(vec2(pixel.x*.26,along*.68));
    float rim=smoothstep(1.28,1.52,abs(p.x+13.5));
    col=mix(vec3(.042,.11,.31),vec3(.18,.44,.74),.52*sheet+.29*lane+.19*streak);
    col+=vec3(.11,.13,.19)*(n.y+.56*rim+.62*step(.84,streak));
    float froth=1.-smoothstep(.07,.49,p.y-bottom-.24*pix-.19*sheet);
    col=mix(col,vec3(.54,.71,.92),clamp(.72*froth+rush*(.18+.47*streak),0.,1.));
    col*=clamp(.68+illumination*.31,.70,1.04);
  }
  if(kind==11) col=vColor*(.93+.24*n.y+.1*n.x+.07*n.z);
  if(kind==8) col+=daylight*vec3(.04,.12,.14);
  if(kind!=5 && kind!=17 && kind!=11) col*=mix(vec3(1.),vec3(.39,.62,.89),night*(1.-smoothstep(.65,1.76,incident.r)));
  float fog=smoothstep(19.,98.,d);
  vec3 mist=mix(vec3(.105,.15,.42),vec3(.58,.33,.71),.51*exp(-max(0.,e)*12.));
  mist=mix(mist,vec3(.20,.39,.53),daylight);
  col*=1.-.42*daylight*smoothstep(45.,75.,d);
  col=mix(col,mix(mist,vec3(.036,.095,.247),night),fog*.94);
  vec2 lightAxis=vec2((p.x-eye.x)/max(1.,eye.z-p.z),e)-sunPos;
  col+=vec3(.55,.21,.10)*exp(-length(lightAxis*vec2(6.,12.)))*fog*(1.-night);
  float angle=atan(lightAxis.y,lightAxis.x);
  float rays=.55+.22*sin(angle*17.+clock*.18)+.15*sin(angle*29.)+.08*sin(angle*49.);
  col+=vec3(1.,.51,.22)*pow(rays,2.)*.29*exp(-length(lightAxis)*7.)*fog*(1.-night);
  col+=vec3(.014,.021,.062);
  gl_FragColor=vec4(col,1.);
}
`;

export const water = common + /* glsl */ `
uniform sampler2D reflection;
uniform vec2 duckPos;
varying vec2 slope;
varying vec3 positionWorld;
void main() {
  vec2 screenUV=gl_FragCoord.xy/viewport;
  vec2 p=positionWorld.xz;
  float dist=length(p-eye.xz);
  float t=clock;
  // Animate short wavelets in world space so the highlights stay on the lake.
  vec2 grid=floor(p*vec2(9.,25.))/vec2(9.,25.);
  float a=sin(grid.y*19.+sin(grid.x*2.2+t)+t*2.9);
  float b=sin(grid.y*12.-t*1.6+grid.x*1.4+cos(grid.x*3.-t));
  float wave=a*.52+b*.28+.20*sin(t*5.+grid.y*51.+grid.x*3.);
  float tip=noise2(grid*vec2(3.,22.)+vec2(t*.3,t*1.3));
  float radius=length((p-duckPos)*vec2(.82,1.));
  float wake=sin(radius*13.-t*5.3)*smoothstep(.32,.72,radius)*max(0.,1.-radius*.5);
  vec2 mirror=vec2(screenUV.x,2.*(1.-horizon)-screenUV.y);
  float ripple=(wave+.47*(tip-.5)+wake)*(.007+min(.023,dist*.00038));
  mirror+=vec2(ripple*.36,ripple)+slope*vec2(.078,.12);
  vec3 reflected=texture2D(reflection,clamp(mirror,.001,.999)).rgb;
  float edge=smoothstep(4.,34.,dist);
  vec3 deep=mix(vec3(.025,.085,.25),vec3(.086,.18,.54),edge);
  vec3 color=mix(deep*(1.-.51*night),reflected*vec3(.83,.9,1.08),.48+.32*edge);
  color+=vec3(.04,.08,.14)*wave;
  color+=vec3(.29,.4,.64)*smoothstep(1.03,1.29,wave+tip*.42);
  color+=max(0.,wake)*vec3(.32,.53,.68);
  color+=vec3(.47,.63,.81)*smoothstep(.035,.34,length(slope));
  color*=.67+.33*smoothstep(.15,.82,radius);
  color+=vec3(1.,.49,.09)*smoothstep(.82,1.,reflected.r)*.34;
  float direction=(p.x-eye.x)/max(1.,eye.z-p.y);
  float shimmer=mix(exp(-abs(direction-sunPos.x+.043*wave)*27.),
                    exp(-abs(direction-moonPos.x+.043*wave)*27.),night);
  color+=mix(mix(vec3(1.,.47,.08),vec3(.82,.95,1.),daylight),vec3(.32,.62,1.),night)*shimmer*
    smoothstep(.32,.96,tip+wave*.42)*(.22+.52*edge);
  vec2 falls=(p-vec2(-13.5,-20.86))*vec2(.44,1.);
  float pool=length(falls)+.14*wave+.25*(tip-.5);
  float foam=1.-smoothstep(.55,1.48,pool);
  color=mix(color,vec3(.10,.34,.58),foam*.72);
  color+=vec3(.27,.32,.41)*foam*step(.42,tip+.18*wave);
  float front=length(p-vec2(-13.5,-20.86))-(t-fallTime-.47)*4.;
  color+=vec3(.36,.73,.96)*exp(-abs(front)*2.)*(1.-smoothstep(.8,2.6,t-fallTime));
  gl_FragColor=vec4(color,1.);
}
`;

export const waterVertex = /* glsl */ `
varying vec3 positionWorld;
varying vec2 slope;
uniform vec3 splash, landing;
uniform float clock, fallTime;
// Height and radial derivative of a travelling, damped wave packet.
vec3 waveAt(vec2 p,vec3 origin){
  float age=clock-origin.z;
  if(age<0. || age>2.8) return vec3(0.);
  vec2 offset=p-origin.xy;
  float r=length(offset);
  float q=r-3.4*age;
  float envelope=.096*exp(-q*q*1.45-age*.77)*(1.-smoothstep(2.,2.8,age));
  float height=envelope*sin(7.*q);
  float derivative=7.*envelope*cos(7.*q)-2.9*q*height;
  return vec3(height,derivative*offset/max(.01,r));
}
void main(){
  vec4 wp=modelMatrix*vec4(position,1.);
  vec3 wave=waveAt(wp.xz,splash)+1.3*waveAt(wp.xz,landing)
    +waveAt(wp.xz,vec3(-13.5,-20.86,fallTime+.47));
  wp.y+=wave.x;
  slope=wave.yz;
  positionWorld=wp.xyz;
  gl_Position=projectionMatrix*viewMatrix*wp;
}
`;
