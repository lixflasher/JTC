'use strict';
function openModelViewer(item, api){
  const el=id=>document.getElementById(id);
  const dialog=el('modelDialog'), stage=el('modelCanvas'), tools=el('modelTools');
  if(dialog.open)return;
  const ctx=stage.getContext('2d',{willReadFrequently:true});
  const events=new AbortController(), listen=(node,type,fn)=>node.addEventListener(type,fn,{signal:events.signal});
  const poses={iso:[-.55,.56],top:[0,Math.PI/2],front:[0,0],bottom:[0,-Math.PI/2]};
  const views=tools.querySelectorAll('[data-pose]');
  let yaw,pitch,zoom=1,drag,worker,framePending=false,dirty=false,serial=0;
  let initialMesh=null, ready=false;
  el('modelName').textContent=item.code+'   ·   '+item.model+'   /   3D 外观';
  function release(){
    worker?.terminate(); worker=null; initialMesh=null;
    dirty=framePending=ready=false; drag=null; serial++;
    stage.width=stage.height=1;
    stage.hidden=el('modelMetrics').hidden=el('modelSource').hidden=true;
    tools.inert=true;
  }
  function message(text,retry=false){
    el('modelStatus').textContent=text;
    el('retryModel').hidden=!retry;
    el('retryModel').textContent='重新加载';
    el('modelStatus').parentElement.hidden=!text;
  }
  function failed(reason){
    release();
    message(reason,true);
  }
  function draw(){
    if(!worker)return;
    if(framePending){dirty=true;return}
    const rect=stage.getBoundingClientRect();
    if(rect.width<1||rect.height<1)return;
    const ratio=Math.min(1.8,1440/rect.width,960/rect.height);
    framePending=true;
    worker.postMessage({mesh:initialMesh,yaw,pitch,zoom,width:Math.round(rect.width*ratio),height:Math.round(rect.height*ratio)});
    initialMesh=null;
  }
  function pose(name){
    if(name){[yaw,pitch]=poses[name];zoom=1}
    views.forEach(b=>b.setAttribute('aria-pressed',String(name===b.dataset.pose)));
    draw();
  }
  function rotate(dx,dy){
    yaw+=dx;pitch+=dy;pose(null);
  }
  function resize(factor){
    zoom=Math.min(5,Math.max(.45,zoom*factor));draw();
  }
  async function load(refresh){
    release();
    const request=serial;
    message(refresh?'正在重新核对在线模型…':'正在读取三维模型…');
    try{
      const mesh=await api('model',{code:item.code,fp:item.fp,refresh});
      if(request!==serial||!dialog.open)return;
      el('modelMetrics').textContent='外包尺寸   '+mesh.size.map(n=>n.toFixed(2)).join(' × ')+' mm';
      el('modelSource').textContent='EasyEDA  /  '+(mesh.cached?'本地缓存':mesh.volatile?'在线 · 未缓存':'在线模型');
      el('modelSource').title=mesh.title;
      el('modelSource').setAttribute('aria-label',mesh.title+' · '+el('modelSource').textContent);
      stage.hidden=false;
      initialMesh=mesh;
      worker=new Worker('raster.js');
      worker.onerror=()=>{if(serial===request)failed('无法绘制三维模型，请尝试重新加载')};
      worker.onmessage=({data})=>{
        if(request!==serial)return;
        if(!data.touched){failed('模型没有可见的三角面');return}
        if(stage.width!==data.width)stage.width=data.width;
        if(stage.height!==data.height)stage.height=data.height;
        ctx.putImageData(new ImageData(data.pixels,data.width,data.height),0,0);
        if(!ready){
          message('');
          tools.inert=el('modelSource').hidden=el('modelMetrics').hidden=false;
          ready=true;
        }
        framePending=false;
        if(dirty){dirty=false;draw()}
      };
      pose('iso');
    }catch(e){
      if(request===serial){
        failed(e.message||'加载模型失败');
        if(refresh)el('retryModel').textContent='返回已有模型';
      }
    }
  }
  listen(stage,'pointerdown',e=>{
    if(!ready||e.button!==0)return;
    stage.setPointerCapture(e.pointerId);
    drag={x:e.clientX,y:e.clientY,id:e.pointerId};
  });
  listen(stage,'pointermove',e=>{
    if(drag?.id!==e.pointerId)return;
    rotate((e.clientX-drag.x)*.011,(e.clientY-drag.y)*.011);
    drag.x=e.clientX;drag.y=e.clientY;
  });
  listen(stage,'lostpointercapture',()=>{drag=null});
  listen(stage,'wheel',e=>{e.preventDefault();if(ready)resize(1.12**-Math.sign(e.deltaY))});
  listen(stage,'dblclick',()=>pose('iso'));
  listen(stage,'keydown',e=>{
    if(!ready)return;
    const keys={ArrowLeft:()=>rotate(-.15,0),ArrowRight:()=>rotate(.15,0),
      ArrowDown:()=>rotate(0,.15),ArrowUp:()=>rotate(0,-.15),
      Home:()=>pose('iso'),'+':()=>resize(1.2),'=':()=>resize(1.2),'-':()=>resize(1/1.2)};
    if(Object.hasOwn(keys,e.key)){e.preventDefault();keys[e.key]()}
  });
  for(const b of views)listen(b,'click',()=>pose(b.dataset.pose));
  listen(el('modelMinus'),'click',()=>resize(1/1.2));
  listen(el('modelPlus'),'click',()=>resize(1.2));
  listen(el('modelReset'),'click',()=>pose('iso'));
  listen(el('closeModel'),'click',()=>dialog.close());
  listen(el('retryModel'),'click',()=>load(false));
  listen(el('refreshModel'),'click',()=>load(true));
  const observer=new ResizeObserver(()=>{if(ready)draw()});
  observer.observe(stage);
  listen(dialog,'close',()=>{
    release();observer.disconnect();events.abort();
  });
  dialog.showModal();
  load(false);
}
