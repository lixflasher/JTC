'use strict';
// One worker per open viewer. Z points toward the viewer. No WebGL context or animation loop.
let vertices, faces, projected, diameter;

function draw({width:w,height:h,yaw,pitch,zoom}){
  const pixels=new Uint8ClampedArray(4*w*h), depth=new Float32Array(w*h).fill(-Infinity);
  const ca=Math.cos(yaw), sa=Math.sin(yaw), cp=Math.cos(pitch), sp=Math.sin(pitch);
  const s=zoom*Math.min(w,h)*.91/diameter, p=projected;
  for(let i=0;i<vertices.length;i+=3){
    const x=vertices[i],y=vertices[i+1],z=vertices[i+2];
    const v=sa*x+ca*y;
    p[i]=w/2+s*(ca*x-sa*y);
    p[i+1]=h/2-s*(sp*v+cp*z);
    p[i+2]=s*(sp*z-cp*v);
  }
  let touched=0;
  for(let i=0;i<faces.length;i+=4){
    const a=faces[i]*3,b=faces[i+1]*3,c=faces[i+2]*3,color=faces[i+3];
    const x0=p[a],y0=p[a+1],z0=p[a+2];
    const x1=p[b],y1=p[b+1],x2=p[c],y2=p[c+1];
    const u=x1-x0,v=y1-y0,t=p[b+2]-z0, m=x2-x0,n=y2-y0,k=p[c+2]-z0;
    const det=u*n-v*m;
    if(Math.abs(det)<1e-7)continue;
    const l=Math.max(0,Math.ceil(Math.min(x0,x1,x2))),r=Math.min(w-1,Math.floor(Math.max(x0,x1,x2)));
    const top=Math.max(0,Math.ceil(Math.min(y0,y1,y2))),bottom=Math.min(h-1,Math.floor(Math.max(y0,y1,y2)));
    if(l>r||top>bottom)continue;
    // Two-sided studio lighting from screen upper left plus a narrow cool rim.
    const nx=v*k-t*n, ny=t*m-u*k, inv=Math.sign(det)/Math.hypot(nx,ny,det);
    const X=nx*inv,Y=ny*inv,Z=det*inv;
    const diffuse=Math.max(0,-.38*X-.71*Y+.59*Z);
    const spec=Math.pow(Math.max(0,-.22*X-.39*Y+.89*Z),22);
    const rim=Math.max(0,.78*X-.52*Y+.28*Z);
    const light=.49+.48*diffuse+.10*Z, shine=9+spec*46+rim**4*28;
    const red=(color>>16)*light+shine, green=((color>>8)&255)*light+shine*1.06;
    const blue=(color&255)*light+shine*1.22+4;
    const stepA=n/det,stepB=-v/det;
    for(let y=top;y<=bottom;y++){
      let alpha=((l-x0)*n-(y-y0)*m)/det, beta=((y-y0)*u-(l-x0)*v)/det;
      for(let x=l,j=y*w+l;x<=r;x++,j++,alpha+=stepA,beta+=stepB){
        if(alpha<-.000001||beta<-.000001||alpha+beta>1.000001)continue;
        const z=z0+alpha*t+beta*k;
        if(z<depth[j])continue;
        depth[j]=z;
        pixels[4*j]=red; pixels[4*j+1]=green; pixels[4*j+2]=blue; pixels[4*j+3]=255;
        touched++;
      }
    }
  }
  // A short contact shadow at depth discontinuities separates metal leads from the housing.
  for(let y=3;y<h-3;y++)for(let j=y*w+3;j<(y+1)*w-3;j++){
    if(!pixels[4*j+3])continue;
    const z=depth[j]+4;
    const dark=1-.1*((depth[j-3]>z)+(depth[j+3]>z)+(depth[j-w*3]>z)+(depth[j+w*3]>z));
    pixels[4*j]*=dark; pixels[4*j+1]*=dark; pixels[4*j+2]*=dark;
  }
  self.postMessage({pixels,width:w,height:h,touched},[pixels.buffer]);
}

self.onmessage=({data})=>{
  if(data.mesh){
    const mesh=data.mesh;
    vertices=Float64Array.from(mesh.vertices,(v,i)=>v-mesh.center[i%3]);
    faces=new Uint32Array(mesh.faces);
    projected=new Float64Array(vertices.length);
    diameter=Math.hypot(...mesh.size);
  }
  draw(data);
};
