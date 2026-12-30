// Capture coordinates refer to the symbol body, pads use EasyEDA's top view.
function slotSize(w,h,diameter,slot){
  return w>h ? [slot||diameter,diameter] : [diameter,slot||diameter];
}

function renderGeometry(item, pcb) {
  const ns = 'http://www.w3.org/2000/svg';
  const svg = document.createElementNS(ns, 'svg');
  svg.setAttribute('role','img');
  svg.setAttribute('aria-label',item.code + (pcb?' 顶层焊盘预览':' 原理图符号预览'));
  const xs=[], ys=[];
  const point=(x,y)=>{xs.push(x);ys.push(y)};
  function add(tag, attrs, label, number) {
    const el=document.createElementNS(ns,tag);
    for (const [k,v] of Object.entries(attrs)) el.setAttribute(k,v);
    if(number)el.dataset.pin=number;
    if(label) {
      const tip=document.createElementNS(ns,'title');
      tip.textContent=label;
      el.append(tip);
    }
    svg.append(el);
    return el;
  }
  if (pcb) {
    const obscured=new Set();
    for(const [x,y,w,h,angle,num,shape='RECT',hole=0,slot=0,outline] of item.pads) {
      const [a,b]=angle%180?[h,w]:[w,h];
      point(x-a/2,y-b/2); point(x+a/2,y+b/2);
      if(shape==='POLYGON'||shape==='POLYLINE'){
        for(let i=0;i<outline.length;i+=2)point(outline[i],outline[i+1]);
        const open=shape==='POLYLINE';
        add(open?'polyline':'polygon',{points:outline.join(' '),class:open?'pad source-open':'pad'},
            (open?'未闭合轮廓 ':'异形焊盘 ')+num,num);
      }else if(shape!=='HOLE'){
        add('rect',{x:x-a/2,y:y-b/2,width:a,height:b,rx:shape==='RECT'?0:Math.min(a,b)/2,class:'pad'},'焊盘 '+num,num);
      }
      if(hole){
        const [width,height]=slotSize(a,b,hole,slot);
        add('rect',{x:x-width/2,y:y-height/2,width,height,rx:hole/2,class:'bore'},
            shape==='HOLE'?'非金属化孔':(slot?'金属化槽孔 ':'金属化通孔 ')+num,shape==='HOLE'?'':num);
        if(num)add('text',{x,y:y+b*.85,'font-size':Math.min(a,b)*.31,'text-anchor':'middle',fill:'#fff'}).textContent=num;
        continue;
      }
      if(item.repeated?.[num]||item.pcbOnly?.includes(num)||item.pads.length<=(item.vias?16:6)||Math.min(a,b)>5) {
        const size=Math.min(a,b)*Math.min(.36,1.1/num.length);
        if(item.vias?.some(([u,v,d])=>Math.abs(u-x)<=d/2+size*num.length*.35 && Math.abs(v-y)<=d/2+size*.5)){
          obscured.add(num);
          continue;
        }
        const text=add('text',{x,y,'font-size':size,'text-anchor':'middle','dominant-baseline':'central',
          class:shape==='POLYLINE'?'padnum open-label':'padnum'});
        text.textContent=num;
      }
    }
    if(obscured.size)svg.dataset.obscured=[...obscured].join('、');
    // In diagnostic mode show only the via location and outer diameter. This
    // does not claim an electrical connection, drill size or solder mask.
    for(const [x,y,d] of item.vias||[]){
      point(x-d/2,y-d/2);point(x+d/2,y+d/2);
      add('circle',{cx:x,cy:y,r:d/2,class:'source-via'},'过孔位置 · 外径 '+toMM(d)+' mm');
    }
  } else {
    const pins=[];
    for (const shape of item.symbol) {
      const [kind,x,y,X,Y,name]=shape;
      point(x,y); point(X,Y);
      const width=Math.abs(X-x),height=Math.abs(Y-y);
      const attrs={class:'body','vector-effect':'non-scaling-stroke'};
      if(kind==='Rect') add('rect',{...attrs,x:Math.min(x,X),y:Math.min(y,Y),width,height});
      else if(kind==='Ellipse') add('ellipse',{...attrs,cx:(x+X)/2,cy:(y+Y)/2,rx:width/2,ry:height/2});
      else if(kind==='Arc') {
        const [sx,sy,ex,ey]=shape.slice(5);
        const cx=(x+X)/2, cy=(y+Y)/2;
        // Capture arcs run counterclockwise. SVG screen coordinates grow downward.
        const large=(sx-cx)*(ey-cy)-(sy-cy)*(ex-cx)>0?1:0;
        add('path',{...attrs,d:'M '+sx+' '+sy+' A '+width/2+' '+height/2+' 0 '+large+' 0 '+ex+' '+ey});
      }
      else {
        const pin=kind==='SymbolPinScalar';
        const number=pin?shape[6]:'';
        add('line',{...attrs,x1:x,y1:y,x2:X,y2:Y,class:pin?'pin':'body'},number?number+' · '+name:name,number);
        if(pin) pins.push([x,y,X,Y,name,number]);
      }
    }
    for(const [cx,cy,,,name,num] of pins) add('circle',{cx,cy,r:pins.length>8?2.5:.85,class:'terminal','vector-effect':'non-scaling-stroke'},name,num);
    // Keep tooltips on dense drawings. Only label simple, horizontal pin rows with room for both names.
    const boxes=item.symbol.filter(([kind])=>kind==='Rect');
    if(item.showPinNames && boxes.length===1 && pins.length<=6 &&
       pins.every(([x,y,X,Y])=>x!==X && y===Y) && !item.symbol.some(([kind])=>kind==='Line'||kind==='Arc')) {
      const width=Math.abs(boxes[0][3]-boxes[0][1]);
      for(const [x,,X,Y,name,num] of pins) {
        const row=pins.filter(p=>p[3]===Y);
        if(!name || row.reduce((sum,p)=>sum+7*p[4].length+8,0)>width) continue;
        add('text',{x:X+(x<X?5:-5),y:Y,'text-anchor':x<X?'start':'end',
          'dominant-baseline':'central','font-size':7,fill:'#234878',class:'pin-name'},name,num).textContent=name;
      }
    }
  }
  if(!xs.length) return null;
  const x=Math.min(...xs), y=Math.min(...ys), w=Math.max(...xs)-x, h=Math.max(...ys)-y;
  const m=Math.max(w,h,1)*.12;
  svg.setAttribute('viewBox',[x-m,y-m,w+2*m,h+2*m].join(' '));
  return svg;
}

function diagramButton(row){
  const b=action('查看源图',()=>showSource(row),'btn-secondary btn-xs match-template');
  b.title='查看 '+row.code+' 的原始焊盘和异常位置';
  b.disabled=running;
  return b;
}
function showSource(row){
  const data=row.diagram;
  const svg=renderGeometry(data,true);
  const full=svg.getAttribute('viewBox');
  const pane=element('div','','source-view');
  const tools=element('div','','source-views');
  const summary=element('p');
  summary.setAttribute('role','status');
  const holes=data.pads.filter(p=>p[6]==='HOLE').length;
  const vias=data.vias||[],codes=Object.keys(data.repeated||{});
  const conflicts=data.pcbOnly||[];
  const open=data.pads.some(p=>p[6]==='POLYLINE');
  const title=codes.length?'同号焊盘':data.pcbOnly?'脚号不一致':vias.length?'封装内过孔':'焊盘检查';
  const notes=[(data.pads.length-holes)+' 块焊盘'];
  if(codes.length)notes.push(codes.length+' 组重复脚号');
  if(conflicts.length)notes.push(conflicts.length+' 个脚号仅 PCB 有');
  if(holes)notes.push(holes+' 个非金属化孔');
  if(vias.length)notes.push(vias.length+' 个过孔');
  function select(num){
    const subset=data.pads.filter(p=>p[5]===num);
    // Change only the viewport. Holes and surrounding pads remain in the drawing.
    const focus=num==='@vias'?{pads:[],vias}:{pads:subset};
    const view=num?renderGeometry(focus,true).getAttribute('viewBox'):full;
    svg.setAttribute('viewBox',view);
    for(const pad of svg.querySelectorAll('.pad')){
      pad.classList.toggle('linked-pin',num?pad.dataset.pin===num:
        codes.includes(pad.dataset.pin)||conflicts.includes(pad.dataset.pin));
    }
    for(const b of tools.children)b.setAttribute('aria-pressed',String(b.dataset.pinNumber===num));
    summary.textContent=num==='@vias'?vias.length+' 个过孔 · 仅显示位置与外径':
      num?num+' 脚 · '+subset.length+' 块焊盘':notes.join(' · ');
    svg.setAttribute('aria-label',data.code+' 源模型顶层示意图，'+summary.textContent);
  }
  for(const num of ['',...codes.slice(0,12),...(vias.length?['@vias']:[])]){
    const b=action(num==='@vias'?'放大过孔区':num?'放大 '+num+' 脚 × '+data.repeated[num]:'完整封装',()=>select(num));
    b.dataset.pinNumber=num;tools.append(b);
  }
  tools.hidden=tools.childElementCount<2;
  const legend=[];
  if(codes.length)legend.push('青色标出同号焊盘');
  if(conflicts.length)legend.push('青色标出原理图中找不到的 PCB 脚号');
  if(vias.length)legend.push('紫色圆点标出过孔位置和外径');
  if(svg.dataset.obscured)legend.push('与过孔重叠的标注为 '+svg.dataset.obscured+' 号焊盘');
  if(open)legend.push('虚线为未闭合的源轮廓');
  pane.append(tools,svg,summary);
  if(legend.length)pane.append(element('p',legend.join('，')+'。'));
  if(row.message)pane.append(element('p',row.message.split('\n')[0]));
  pane.append(element('p','只读顶层示意图，未转换、未写库。请按厂家图纸复核后处理。'));
  select('');
  dialog(title+' · '+data.code,[pane],'关闭');
}

// Join by the explicit physical number, never by display order or repeated names.
const toMM=value=>Number((value*.254).toFixed(3));
function pinPairs(item){
  const numbers=new Map();
  function add(num,key,value){
    if(!numbers.has(num))numbers.set(num,{num,pins:[],pads:[]});
    numbers.get(num)[key].push(value);
  }
  for(const s of item.symbol)if(s[0]==='SymbolPinScalar')add(s[6]||'','pins',s[5]);
  for(const p of item.pads)if(p[6]!=='HOLE')add(p[5]||'','pads',p);
  return [...numbers.values()].sort((a,b)=>a.num.localeCompare(b.num,'en',{numeric:true})).map(row=>{
    row.name=row.pins.join(' / ');
    row.error=!row.num?'缺少脚号':!row.pins.length?'未找到引脚':!row.pads.length?'未找到焊盘':
      row.pads.length!==1||row.pins.length!==1?'编号重复':'';
    return row;
  });
}
function highlightPin(root,row){
  for(const node of root.querySelectorAll('[data-pin]')){
    node.classList.toggle('linked-pin',!!row&&!row.error&&node.dataset.pin===row.num);
  }
}
function labelDensePin(drawings,row){
  drawings.querySelector('.pin-callout')?.remove();
  const line=drawings.querySelector('.pin.linked-pin');
  if(!line||drawings.querySelector('.pin-name.linked-pin'))return;
  const svg=line.ownerSVGElement;
  const box=svg.viewBox.baseVal;
  const font=Math.max(box.width,box.height)*.04;
  const left=line.x2.baseVal.value<box.x+box.width/2;
  const vertical=line.x1.baseVal.value===line.x2.baseVal.value;
  const top=line.y2.baseVal.value<box.y+box.height/2;
  const text=document.createElementNS(svg.namespaceURI,'text');
  text.setAttribute('class','pin-callout');
  text.setAttribute('stroke-width',font*.28);
  text.setAttribute('font-size',font);
  text.setAttribute('dominant-baseline','central');
  text.setAttribute('text-anchor',left?'start':'end');
  text.setAttribute('x',line.x2.baseVal.value+(vertical?0:(left?1:-1)*font*.65));
  text.setAttribute('y',line.y2.baseVal.value+(vertical?(top?1:-1)*font:0));
  text.textContent=[row.num,row.name].filter(Boolean).join(' · ');
  svg.append(text);
  const max=left?box.x+box.width-text.x.baseVal[0].value:text.x.baseVal[0].value-box.x;
  if(text.getComputedTextLength()>max)text.textContent=row.num;
}
function wireDiagrams(root,rows,select){
  const lookup=new Map(rows.map(row=>[row.num,row]));
  const target=e=>lookup.get(e.target.dataset.pin);
  root.onpointerover=e=>{if(target(e))select(target(e),false)};
  root.onpointerleave=()=>select(null,false);
  root.onclick=e=>{if(target(e))select(target(e),true)};
}
function openPinMap(item){
  const rows=pinPairs(item);
  const issues=rows.filter(r=>r.error);
  const panel=element('div','','pin-map');
  const tools=element('div','','pin-controls');
  const search=element('input');
  search.type='search';search.placeholder='查脚号或名称，如 VOUT';
  search.setAttribute('aria-label','查脚号或名称');
  const matchCount=element('small');
  const choices=element('div','','pin-choices');
  tools.append(search,matchCount,choices);
  const drawings=element('div','','pin-drawings');
  for(const pcb of [false,true]){
    const area=element('section','',pcb?'pin-layout':'pin-schematic');
    const label=element('h4',pcb?'PCB 焊盘 · 顶视图':'Capture 原理图');
    area.append(label,renderGeometry(item,pcb)||element('span','未加载图形，请先读取在线焊盘'));
    drawings.append(area);
  }
  const details=element('div','','pin-details');
  details.setAttribute('role','status');
  const footer=element('div','','pin-help');
  const summary=element('b',issues.length?'有 '+issues.length+' 组脚号需核对':rows.length+' 组脚号一一对应',issues.length?'review-error':'');
  footer.append(summary,element('span','指向图形查看，点击锁定 · ↑ ↓ 切换引脚 · 尺寸来自预览模型'));
  panel.append(tools,drawings,details,footer);
  let selected,visible;
  function show(row,lock){
    if(lock)selected=row;
    const active=row||selected;
    highlightPin(drawings,active);
    labelDensePin(drawings,active);
    for(const b of choices.children)b.setAttribute('aria-pressed',String(b.dataset.number===active?.num));
    details.replaceChildren();
    if(!active){details.textContent='没有匹配的引脚';return}
    const {num,name,error,pads}=active;
    details.append(element('strong',[num?'引脚 '+num:'缺号',name].filter(Boolean).join(' · ')));
    if(error){details.append(element('span',error+'，已停用这一组联动。','review-error'));return}
    const [,,w,h,angle,,shape,hole,slot]=pads[0];
    const [a,b]=angle%180?[h,w]:[w,h];
    const mm=toMM;
    const drill=hole?(slot?' · 槽孔 '+slotSize(a,b,hole,slot).map(n=>mm(n)).join(' × '):' · 孔径 '+mm(hole))+' mm':'';
    details.append(element('span','↔  焊盘 '+num,'mono'),
      element('span',(shape==='POLYGON'?'异形外廓 ':'')+mm(a)+' × '+mm(b)+' mm'+drill,'mono'));
    if(lock)choices.querySelector('[aria-pressed=true]')?.scrollIntoView({block:'nearest'});
  }
  function filterPins(){
    const q=search.value.trim().toUpperCase();
    visible=rows.filter(row=>row.num.toUpperCase().includes(q)||row.name.toUpperCase().includes(q));
    matchCount.textContent=visible.length+' / '+rows.length+' 组';
    choices.replaceChildren(...visible.map(row=>{
      const b=action('',()=>show(row,true),'pin-choice');
      b.append(element('b',row.num||'?','mono'),element('span',row.name||'未命名'));
      b.dataset.number=row.num;
      b.title=row.error||row.name;
      if(row.error)b.append(element('small','需核对','review-error'));
      return b;
    }));
    show(visible.find(r=>q&&r.num.toUpperCase()===q)||visible[0],true);
  }
  search.oninput=filterPins;
  panel.onkeydown=e=>{
    if(e.isComposing)return;
    if(e.key==='Escape'){e.preventDefault();$('modal').close();return}
    if(e.key==='Enter'&&e.target===search)e.preventDefault();
    if(!['ArrowUp','ArrowDown'].includes(e.key)||!visible.length)return;
    e.preventDefault();
    const index=visible.indexOf(selected);
    show(visible[(index+(e.key==='ArrowDown'?1:-1)+visible.length)%visible.length],true);
    if(e.target!==search)choices.querySelector('[aria-pressed=true]')?.focus();
  };
  wireDiagrams(drawings,rows,(row,lock)=>{
    if(lock&&row&&!visible.includes(row)){search.value='';filterPins()}
    show(row,lock);
  });
  dialog(item.code+' · '+(item.model||'')+' · 引脚对照',[panel],'关闭');
  filterPins();
  search.focus();
}
