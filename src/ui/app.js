'use strict';
const $ = id => document.getElementById(id);
const all = selector => [...document.querySelectorAll(selector)];
const element = (tag, label='', cls='') => {
  const node = document.createElement(tag);
  node.className=cls;
  node.textContent=label;
  return node;
};
function action(label, fn, cls='btn-secondary btn-xs'){
  const b=element('button',label,cls);
  b.type='button';
  b.onclick=fn;
  return b;
}
const token=location.hash.slice(1)||sessionStorage.getItem('session');
sessionStorage.setItem('session',token);
history.replaceState(null,'','/');
function api(op,data={}){
  return postLocal(op,JSON.stringify(data),{'Content-Type':'application/json'});
}
async function postLocal(op,body,headers){
  const r=await fetch('/api/'+op,{method:'POST',headers:{...headers,'X-Session':token},body});
  const result=await r.json();
  if(!r.ok)throw Object.assign(Error(result.error||'操作失败'),{
    kind:result.kind,diagram:result.diagram,pauseDownloads:result.pauseDownloads});
  return result;
}
function safe(fn){
  return async event=>{try{await fn(event)}catch(e){notify(e.message,true)}};
}
function bind(id,fn){$(id).onclick=safe(fn)}
function copy(text){return navigator.clipboard.writeText(text).then(()=>notify('已复制到剪贴板'))}

const kind=p=>partKey[p.group]||'other';
const records=new Map(),catalog=new Map();
let path='',view='all',filter='all',sort=0,pcb=true,selected=null,personal=false,libraryError='',scale=1;
let pinned=null, saving=Promise.resolve();
window.appearance={
  ready:api('preferences').then(data=>{pinned=data.groups??null;return data}).catch(()=>{notify('外观设置读取失败');return {}}),
  save(data){
    saving=saving.catch(()=>{}).then(()=>api('preferences',{...data}));
    saving.catch(e=>notify('设置保存失败 · '+e.message));
    return saving;
  }
};
let tokens=[],batch=[],sessions=[],running=false,preview=false,readOnly=false,toastTimer;
let queue={codes:[]};
const checked=new Set();
let anchor=null,returnTo=null;
const input=$('chipInput'), motion=matchMedia('(prefers-reduced-motion: reduce)');
const compact=matchMedia('(max-width:1120px)'),small=matchMedia('(max-width:820px)');
const status={blocked:'未通过',pending:'待处理',paused:'已暂停',added:'新增',reused:'复用',failed:'失败',wait:'等待',run:'导入中',ready:'预检通过',existing:'库内已有',stored:'已入库',unchecked:'未预检',checking:'预检中',skipped:'不贴装'};
function notify(text){
  $('notice').textContent=text;
  $('notice').classList.add('show');
  clearTimeout(toastTimer);
  toastTimer=setTimeout(()=>$('notice').classList.remove('show'),2600);
}
function setHint(text,error=false){
  if($('chipFeedback').textContent!==text)$('chipFeedback').textContent=text;
  $('chipFeedback').classList.toggle('err',error);
}
function dialog(title,nodes,button,fn){
  $('dlgTitle').textContent=title;
  $('bodyText').replaceChildren(...nodes);
  $('cancel').hidden=!fn;
  $('accept').textContent=button;
  $('accept').disabled=false;
  $('dialogForm').onsubmit=e=>{
    e.preventDefault();
    if(!fn || fn()!==false)$('modal').close();
  };
  $('modal').showModal();
}
$('cancel').onclick=$('dismiss').onclick=()=>$('modal').close();
function setPressed(parent,field,value){
  for(const b of $(parent).querySelectorAll('button'))b.setAttribute('aria-pressed',String(b.dataset[field]===value));
}
function updateCharge(done){
  const wrap=$('queueWrap'),bar=$('charge');
  const failed=batch.filter(j=>['failed','pending'].includes(j.state)).length;
  const paused=batch.some(j=>j.state==='paused');
  const state=preview?'preview':running?'running':failed?(failed===batch.length?'failed':'partial'):paused?'paused':'complete';
  wrap.dataset.state=state;
  bar.hidden=false;
  if(preview){
    done=batch.filter(j=>!['unchecked','checking'].includes(j.state)).length;
    $('chargeLabel').textContent='预检 '+done+' / '+batch.length;
    bar.setAttribute('aria-valuenow',Math.round(done*100/batch.length));
    bar.setAttribute('aria-valuetext',done+' / '+batch.length+' 已核对');
    $('energy').style.transform='scaleX('+(done/batch.length)+')';
    return;
  }
  const [glyph,label]={
    running:['activity',done+'/'+batch.length+' 已处理'],
    paused:['pause',done+'/'+batch.length+' 已处理'],
    partial:['triangle-alert','部分需处理'],
    failed:['circle-x',batch.some(j=>j.state==='pending')?'需处理':'导入失败'],
    complete:['circle-check',batch.every(j=>j.state==='reused')?'已全部复用':'导入完成']
  }[state];
  if($('chargeLabel').textContent!==label)$('chargeLabel').innerHTML=icon(glyph)+label;
  const pct=Math.round(done*100/batch.length);
  bar.setAttribute('aria-valuenow',pct);
  bar.setAttribute('aria-valuetext',done+' / '+batch.length+' 已处理，需处理 '+failed+' 颗');
  $('energy').style.transform='scaleX('+(done/batch.length)+')';
  if(window.jtcHud){
    if(running){
      const cur=batch.find(j=>j.state==='run');
      window.jtcHud.setRun({active:true,done,total:batch.length,code:cur?.code||'',stage:cur?.detail||'转换中'});
    }else{
      window.jtcHud.setRun({active:false});
      const focusErr=()=>{
        $('queueWrap').hidden=false;
        const btn=$('queueList').querySelector('.b-failed')?.closest('.queue-row')?.querySelector('button');
        btn?.focus();
      };
      if(state==='complete'){
        const added=batch.filter(j=>j.state==='added').length;
        const reused=batch.filter(j=>j.state==='reused').length;
        const detail=[added?'新增 '+added:'',reused?'复用 '+reused:''].filter(Boolean).join(' / ');
        window.jtcHud.showReceipt('complete','✓ 入库完成'+(detail?' · '+detail:''),null);
      }else if(state==='partial'){
        window.jtcHud.showReceipt('partial','✕ 部分中断 · 失败 '+failed+' 颗',focusErr);
      }else if(state==='failed'){
        window.jtcHud.showReceipt('failed','✕ 导入中断 · 失败 '+failed+' 颗',focusErr);
      }else{
        window.jtcHud.showReceipt('','',null);
      }
      syncHudTelemetry();
    }
  }
}
function badge(s){
  const colors={blocked:'failed',pending:'failed',paused:'wait',ready:'added',existing:'reused',stored:'wait',checking:'run',unchecked:'wait',skipped:'wait'};
  return element('span',status[s],'badge b-'+(colors[s]||s));
}
function splitCodes(s){return s.toUpperCase().split(/[\s,，;；、]+/).filter(Boolean)}
function valid(s){return /^C[1-9][0-9]{0,11}$/.test(s)}
function pageId(text){
  return /^https:\/\/item\.szlcsc\.com\/([1-9][0-9]{0,11})\.html(?:[?#][^\s]*)?$/i.exec(text.trim())?.[1];
}
function hasLink(text){return /https?:\/\//i.test(text)}
async function identifyPage(){
  if(running||readOnly)return;
  const id=pageId(input.value);
  if(!id){setHint('请单独输入国内商城商品页链接，或复制“商品编号”一行。',true);return}
  input.value='https://item.szlcsc.com/'+id+'.html';
  lock(true);setHint('正在核对立创商城商品页…');
  let item;
  try{item=await api('item',{id})}
  catch(e){lock(false);setHint(e.message,true);return}
  lock(false);
  const known=records.has(item.code)?'库内已有':'待预检';
  dialog('核对商城料号',[
    element('strong',item.code+' · '+item.model,'mono'),
    element('p',[item.maker,item.package,known].filter(Boolean).join(' · ')),
    element('p','仅加入输入框，核对后再预检或导入。')
  ],'加入料号',()=>collect(item.code));
}
function invalidate(){
  if(review&&!review.bom&&!review.submitted)forgetReview();
  if(batch.length&&!records.has(selected))renderTable();
  if(preview&&batch.length)$('chipFeedback').dataset.stale='1';
  batch=[];preview=false;$('queueWrap').hidden=true;
  window.jtcHud?.setRun({active:false});
  window.jtcHud?.showStamp('','');
  if(view==='batch')changeTab('all');
  updateBanner();
}
function renderTokens(extra=''){
  all('#chipBox .chip').forEach(c=>c.remove());
  for(const code of tokens){
    const tag=element('span',code,'chip'+(!valid(code)?' invalid':records.has(code)?' dup-lib':''));
    tag.title=!valid(code)?'格式错误':records.has(code)?'库内已有':'待导入';
    const remove=action('',()=>{tokens=tokens.filter(v=>v!==code);invalidate();renderTokens();input.focus()},'');
    remove.innerHTML=icon('x');remove.disabled=running;remove.setAttribute('aria-label','移除 '+code);
    remove.onkeydown=e=>{
      if(['Delete','Backspace'].includes(e.key)){e.preventDefault();remove.click()}
    };
    const label=action(code,()=>{
      if(input.value.trim()){setHint('先按回车确认当前输入，再编辑标签。',true);input.focus();return}
      remove.click();input.value=code;renderTokens();input.select();
    },'edit-chip');
    label.setAttribute('aria-label','编辑 '+code);
    label.disabled=running;
    tag.replaceChildren(label,remove);input.before(tag);
  }
  const bad=tokens.filter(t=>!valid(t));
  const busyOrEmpty=running||(!tokens.length&&!input.value.trim());
  const allowed=preview?batch.filter(canSubmit).length:0;
  const link=hasLink(input.value);
  $('btnImport').disabled=busyOrEmpty||readOnly||link||bad.length>0||(preview&&!allowed)||!!$('chipFeedback').dataset.stale;
  $('btnImport').innerHTML=icon('upload')+(preview&&allowed<batch.length?'仅导入通过项':'导入器件');
  const checkLabel=link?'识别链接':'预检';
  if(!running&&$('btnPreview').textContent!==checkLabel)$('btnPreview').innerHTML=icon('eye')+checkLabel;
  $('btnPreview').disabled=busyOrEmpty||readOnly||bad.length>0;
  $('btnClearChips').disabled=busyOrEmpty;
  input.disabled=running;
  input.placeholder=tokens.length?'继续输入料号…':'输入 C 编号、立创商城商品链接，或粘贴 Excel 表格';
  if(readOnly)setHint(libraryError||'正在读取器件库…',true);
  else if(bad.length)setHint('无效料号 '+bad.slice(0,3).join('、')+' · 请移除或更正红色标签，例如 C25804。',true);
  else if(link)setHint('按回车或点“识别链接”在线核对商品，确认后只加入料号。');
  else if(tokens.length&&$('chipFeedback').dataset.stale)setHint('输入或目标库已变化，请重新预览。');
  else setHint(extra||(tokens.length?'共 '+tokens.length+' 颗 · 库内已有 '+tokens.filter(c=>records.has(c)).length+' 颗':'可粘贴多行料号、Excel 表格，或选择 XLSX、CSV、TSV 和 TXT。'));
}
function collect(value=input.value,replace=false){
  const a=splitCodes(value);
  const before=replace?[]:tokens;
  const merged=[...new Set([...before,...a])];
  if(merged.length>100){setHint('每批最多 100 个不同料号，请分批导入。',true);return false}
  const dup=before.length+a.length-merged.length;
  input.value='';tokens=merged;invalidate();
  if(!tokens.length)delete $('chipFeedback').dataset.stale;
  renderTokens(dup?'已合并 '+dup+' 个重复编号，保留 '+tokens.length+' 颗。':'');
  return !!tokens.length&&tokens.every(valid);
}
input.oninput=()=>{invalidate();renderTokens()};
input.onpaste=e=>{
  const text=e.clipboardData.getData('text');
  const labelled=/^商品编号(?:\s*[:：]\s*|\s+)(C[1-9][0-9]{0,11})$/i.exec(text.trim());
  if(labelled||/^https?:\/\//i.test(text.trim())){
    e.preventDefault();
    if(input.value.trim()&&input.selectionEnd-input.selectionStart!==input.value.length){
      setHint('请先确认输入中的内容，或选中后替换。',true);return;
    }
    if(labelled){collect(labelled[1]);return}
    const id=pageId(text);
    if(!id){setHint('请单独粘贴 https://item.szlcsc.com/数字.html 或复制“商品编号”一行。',true);return}
    input.value='https://item.szlcsc.com/'+id+'.html';
    invalidate();renderTokens();return;
  }
  if(isTable(text)){e.preventDefault();openBom(text);return}
  if(splitCodes(text).length>1){e.preventDefault();collect(input.value+' '+text)}
};
input.onkeydown=e=>{
  if(e.isComposing)return;
  if(hasLink(input.value)&&['Enter',',','，',' '].includes(e.key)){
    e.preventDefault();if(e.key==='Enter')identifyPage();return;
  }
  if(['Enter',',','，',' '].includes(e.key)){e.preventDefault();if(input.value.trim())collect()}
  if(e.key==='Backspace'&&!input.value&&tokens.length){
    e.preventDefault();$('chipBox').querySelector('.chip:nth-last-child(2) button:last-child')?.focus();
  }
};
$('chipBox').onclick=e=>{if(e.target===$('chipBox'))input.focus()};
$('btnClearChips').onclick=()=>{collect('',true);input.focus()};
$('loadTxt').onclick=()=>$('txt').click();
$('lastReview').onclick=()=>{if(review&&!running)openReview(review.rows,review.bom)};
async function readList(file){
  if(!file||running)return;
  if(/\.xlsx$/i.test(file.name))return openWorkbook(file);
  if(!/\.(txt|csv|tsv)$/i.test(file.name))return setHint('请选择 XLSX、CSV、TSV 或 TXT。旧版 Excel 请复制带表头的单元格。',true);
  if(file.size>64000)return setHint('文件需小于 64 KB，请拆分后重试。',true);
  try{
    const bytes=await file.arrayBuffer();
    let contents;
    try{contents=new TextDecoder('utf-8',{fatal:true}).decode(bytes)}
    catch{contents=new TextDecoder('gb18030',{fatal:true}).decode(bytes)}
    if(running)return;
    if(!/\.txt$/i.test(file.name)||isTable(contents))return openBom(contents);
    collect(input.value+' '+contents);
  }catch{setHint('无法读取文件，请另存为 UTF-8 后重试。',true)}
}
$('txt').onchange=()=>{
  const file=$('txt').files[0];$('txt').value='';readList(file);
};
function updateBanner(){
  const b=$('bannerAction');
  const errors=batch.filter(j=>['failed','pending'].includes(j.state));
  const [mode,glyph,text]=running?['progress','activity','查看进度']:
    preview?['preview','eye',batch.length>1?'预览下一颗':'查看预览']:
    errors.length?['error','circle-alert','定位失败 · '+errors.length]:
    batch.length?(view==='batch'?['all','library','返回全部']:['batch','list-checks','查看本批 · '+batch.length]):
    ['drop','file-up','拖入 BOM 或料号'];
  b.dataset.action=mode;
  b.innerHTML=icon(glyph);
  b.append(document.createTextNode(text));
  b.title=mode==='drop'?'选取或拖入 XLSX、CSV、TSV、TXT，也可直接拖入料号':text;
}
$('bannerAction').onclick=()=>{
  const mode=$('bannerAction').dataset.action;
  if(mode==='drop'){if(!running)$('txt').click();return}
  if(mode==='batch'||mode==='all'){
    changeTab(mode);
    $('tableScroll').scrollTop=0;
    return;
  }
  if($('queueList').hidden)$('btnCloseQueue').click();
  const next=(batch.findIndex(j=>j.code===selected)+1)%batch.length;
  const target=mode==='preview'?$('queueList').children[next]?.querySelector('button'):
    $('queueList').querySelector(mode==='error'?'.b-failed + button':'.running button');
  if(target){
    target.focus({preventScroll:true});target.scrollIntoView({block:'nearest'});
    if(mode==='preview'){
      target.click();
      if(!compact.matches)$('bannerAction').focus({preventScroll:true});
    }
  }
};
const banner=$('window');
banner.ondragover=e=>{
  e.preventDefault();e.dataTransfer.dropEffect=running?'none':'copy';
  $('dropHint').textContent=running?'正在导入，请稍候':'松开以添加料号，确认后再导入';
  $('dropHint').hidden=false;
};
banner.ondragleave=e=>{if(!banner.contains(e.relatedTarget))$('dropHint').hidden=true};
banner.ondrop=async e=>{
  e.preventDefault();$('dropHint').hidden=true;
  if(running)return;
  const data=e.dataTransfer;
  if(data.files.length>1)return setHint('一次请拖入一个文件。',true);
  if(data.files.length)await readList(data.files[0]);
  else{
    const text=data.getData('text/plain');
    if(!text.trim()||text.length>64000)return setHint('请拖入料号或 64 KB 以内的文件。',true);
    if(isTable(text))return openBom(text);
    collect(input.value+' '+text);
  }
  if(!running)input.focus();
};
function model(code){
  return records.get(code)||catalog.get(code)||{code,model:'尚未预览',group:'未分类'};
}
function counters(rows){
  const counts=new Map();
  for(const j of rows){
    const label=reviewStatus(j);
    counts.set(label,(counts.get(label)||0)+1);
  }
  return [...counts].map(([label,n])=>label+' '+n).join(' · ');
}
function queueControl(){
  const button=$('queueControl');
  button.hidden=!batch.length||preview||readOnly||(running?!(queue.canPause||queue.pausing):!queue.codes.length);
  button.disabled=!!queue.pausing;
  button.textContent=running?(queue.pausing?'正在暂停…':'暂停导入'):'继续 '+queue.codes.length+' 颗';
  button.title=running?'完成当前器件后暂停，保留已完成的结果':'核对目标库，只处理暂停项和可重试的故障';
}
bind('queueControl',async()=>{
  if(preview||readOnly||!queue.id)return;
  if(running){
    if(!queue.canPause||queue.pausing)return;
    const id=queue.id;
    $('queueControl').disabled=true;
    const s=await api('pause',{batchId:id});
    if(queue.id===id&&queue.busy&&s.pauseRequested){
      queue.pausing=true;queueControl();
      setHint('正在完成当前器件，之后暂停。');
    }
    return;
  }
  confirmResume();
});
function confirmResume(){
  if(running||readOnly||!queue.codes.length)return;
  const {id,codes}=queue;
  const issues=sessions[0].rows.filter(j=>codes.includes(j.code)&&j.state==='failed');
  const note=issues.length?'含 '+issues.length+' 个可重试的失败项。请确认网络、访问权限或 16.6 环境已恢复。':'当前器件已处理完，未开始的料号将按原顺序继续。';
  dialog('继续导入 '+codes.length+' 颗',[element('p','目标库 · '+path),element('p',note),
    element('pre',codes.join('  ')),element('p','已完成项和需要人工复核的错误会保留。')],'继续导入',()=>{
      if(id!==queue.id||running)return;
      batch=sessions[0].rows;$('queueList').hidden=false;
      execute('resume',codes.join(' '));
    });
}
function renderQueue(){
  $('queueWrap').hidden=!batch.length;
  queueControl();
  $('btnCloseQueue').textContent=$('queueList').hidden?'展开明细':'收起明细';
  $('btnCloseQueue').setAttribute('aria-expanded',String(!$('queueList').hidden));
  const done=batch.filter(j=>['added','failed','pending','reused'].includes(j.state)).length;
  const summary=counters(batch.filter(j=>j.state!=='run'&&j.state!=='wait'));
  if($('queueCounters').textContent!==summary)$('queueCounters').textContent=summary;
  updateCharge(done);updateBanner();
  $('queueList').replaceChildren(...batch.map(j=>{
    const line=element('div','','queue-row'+(['checking','run'].includes(j.state)?' running':''));
    const title=action(j.code,()=>showJob(j),'btn-ghost btn-xs mono');
    const failed=['failed','pending'].includes(j.state);
    const detail=element('span',j.state==='run'?(j.message||'导入中')+' · '+(j.elapsed||0)+' 秒':
      failed||['paused','blocked','unchecked','checking'].includes(j.state)?j.message||status[j.state]:(j.item||model(j.code)).model);
    detail.title=j.state==='run'?detail.textContent:j.message||detail.textContent;
    line.append(title,detail,reviewBadge(j));
    if(j.diagram){
      line.append(diagramButton(j));
    }else if(canOfferTemplate(j)){
      line.append(templateButton(j));
    }else if(failed||j.state==='paused'){
      const retry=action(failed?'重试':'继续',()=>execute('retry',j.code));
      retry.title='仅处理 '+j.code;retry.disabled=running||readOnly;line.append(retry);
      if(failed)detail.className='err';
    }
    return line;
  }));
  $('copylog').disabled=running;
}
function lock(active){
  running=active;
  queueControl();
  for(const id of ['loadTxt','btnChangePath','refresh','personal','folder','marking','recentFailures','health','lastReview','exportProject'])$(id).disabled=active;
  $('cis').disabled=active||!personal||readOnly;
  $('personal').hidden=personal;
  renderTokens();updateBanner();
}
async function showJob(j){
  if(running)return;
  if(j.diagram)return showSource(j);
  if(canOfferTemplate(j))return chooseTemplate(j);
  if(['blocked','unchecked'].includes(j.state)){
    dialog(status[j.state]+' · '+j.code,[element('pre',j.message||'请重新预检当前批次。')],'关闭');
    return;
  }
  if(['failed','pending','paused'].includes(j.state)){
    const retry=!preview&&!readOnly&&sessions[0]?.rows.includes(j);
    dialog(status[j.state]+' · '+j.code,[element('pre',j.message)],retry?(j.state==='paused'?'继续此项':'重试'):'关闭',retry?()=>{batch=sessions[0].rows;$('queueList').hidden=false;execute('retry',j.code)}:null);
    return;
  }
  let item=records.get(j.code)||j.item||catalog.get(j.code);
  if(!item?.pads?.length){
    lock(true);setHint('正在读取 '+j.code+' 的模型…');
    try{
      item=await api('preview',{text:j.code});
      if(records.has(j.code))records.set(j.code,{...item,state:records.get(j.code).state});
      else catalog.set(j.code,item);
    }catch(e){
      lock(false);setHint(j.code+' · '+e.message,true);
      inspect(undefined);return;
    }
    lock(false);
  }
  inspect(item,true);
}
async function prepare(checkOnly){
  if(running||readOnly)return;
  if(hasLink(input.value))return identifyPage();
  if(!checkOnly&&preview&&!input.value.trim()){
    const approved=batch.filter(canSubmit);
    if(!approved.length)return;
    if(approved.length!==batch.length){openReview(batch,false);return}
    return submitReviewed(batch,false);
  }
  if(!collect())return;
  delete $('chipFeedback').dataset.stale;
  preview=checkOnly;
  batch=tokens.map(code=>({code,state:'unchecked'}));
  $('queueList').hidden=false;
  if(checkOnly){
    forgetReview();
    lock(true);
    if(batch.length>1){
      $('btnPreview').disabled=false;
      $('btnPreview').textContent='停止预检';
    }
    try{
      await checkModels(batch,()=>{
        renderQueue();
        const active=batch.find(j=>j.state==='checking');
        if(active)setHint('正在预检 '+active.code+' · 尚未写入器件库');
      });
    }finally{
      $('btnPreview').innerHTML=icon('eye')+'预检';
      lock(false);renderQueue();
    }
    const first=batch.find(canSubmit);
    inspect(first?.item,!!first);
    const problem=batch.find(j=>!canSubmit(j));
    setHint(problem?problem.code+' · '+problem.message:'预检完成 · 未写库，可点料号查看图形。',!!problem);
    if(batch.length>1||batch.some(canOfferTemplate))rememberReview(batch,false);
    return;
  }
  return execute('start',tokens.join(' '));
}
const states={'等待':'wait','导入中':'run','已导入':'added','已复用':'reused','待处理':'pending','失败':'failed'};
let errorCodes=new Set();
function loadState(s){
  queue={id:s.batchId,busy:s.busy,pausing:s.pauseRequested,canPause:s.canPause,codes:s.resumable||[]};
  errorCodes=new Set(s.errorCodes);
  $('health').dataset.version=s.version||'';
  $('health').title='JTC '+(s.version||'')+' · 检查本机环境与当前器件库';
  if(path!==s.library){
    path=s.library;catalog.clear();clearChecked();resetView();selected=null;sessions=[];
  }
  personal=s.cis;libraryError=s.error;readOnly=!!libraryError;
  const outcomes=new Map(s.jobs.map(j=>[j.code,states[j.status]]));
  records.clear();
  for(const item of s.items)records.set(item.code,{...item,state:item.assetIssue?'blocked':outcomes.get(item.code)||'stored'});
  for(const code of checked)if(!records.has(code))checked.delete(code);
  batch=s.jobs.map(j=>({...j,state:j.deferred?'paused':states[j.status]}));
}
async function execute(op,text,checkedBatch,keepInput=false,onAccepted){
  if(running)return;
  if(['refresh','personal','choose'].includes(op))forgetReview();
  lock(true);
  const start=['start','retry','resume'].includes(op);
  if(start){
    $('btnImport').textContent='检查环境…';
    if($('bomDialog').open){
      $('bomDialog').inert=true;
      $('reviewGo').textContent='检查环境…';
    }
  }
  try{
    let s=await api(op,{text,checked:checkedBatch,library:op==='start'?path:undefined,
      batchId:op==='retry'||op==='resume'?queue.id:undefined});
    if(start){
      $('bomDialog').inert=false;
      if(s.notStarted){
        lock(false);
        if($('bomDialog').open)paintReview();
        setHint(s.notStarted,true);
        dialog('本批尚未开始',[element('p',s.notStarted)],'知道了');
        return;
      }
      if(s.unavailable){
        lock(false);
        const reviewing=$('bomDialog').open;
        if(reviewing)paintReview();
        setHint(s.unavailable,true);
        const note=reviewing?'核对单已保留，修复后可从「查看核对单」继续。':'料号已保留，配置后可重新导入。';
        dialog('本批尚未开始',[element('p',s.unavailable),element('p',note)],'打开环境与库体检',()=>{
          if(reviewing)$('bomDialog').close();
          queueMicrotask(()=>$('health').click());
        });
        return;
      }
      if(onAccepted)onAccepted();
      else if(op==='start')forgetReview();
      $('btnImport').textContent='导入中…';
      if(op==='start')$('energy').style.transform='scaleX(0)';
    }
    preview=false;
    while(s.busy){
      loadState(s);renderQueue();
      const active=s.jobs.find(j=>j.status==='导入中');
      const stage=active?active.code+' · '+(active.message||'导入中'):
        s.jobs.some(j=>j.status==='等待')?'准备导入下一颗':'正在刷新器件库';
      setHint(stage+(s.pauseRequested?' · 当前器件完成后暂停':active?.elapsed>=30?' · 仍在处理，请勿重复提交':' · '+path));
      const row=$('queueList').querySelector('.running');
      if(row&&!$('queueList').hidden)$('queueList').scrollTop=Math.max(0,row.offsetTop-$('queueList').offsetTop-$('queueList').clientHeight+row.offsetHeight);
      await new Promise(resolve=>setTimeout(resolve,420));
      s=await api('state');
    }
    loadState(s);
    if(batch.length){
      if(op==='start'||!sessions.length)sessions.unshift({path,time:new Date().toLocaleTimeString('zh-CN')});
      sessions[0].rows=batch;
    }
    if(op==='start'&&!keepInput){tokens=[];delete $('chipFeedback').dataset.stale}
    if(start)updateReviewResults(op,text);
    lock(false);render();if(batch.length)renderQueue();else invalidate();
    if(readOnly)return;
    if(start){
      const issues=batch.some(j=>['failed','pending'].includes(j.state));
      const paused=batch.some(j=>j.state==='paused');
      setHint(issues?'点击料号查看原因，修复后可重试。':paused?'已暂停 · 结果已保留，可在当前窗口继续。':counters(batch)+' · '+path,issues);
      if(!issues&&!paused&&batch.some(j=>j.state==='added'&&splitCodes(text).includes(j.code)))
        document.dispatchEvent(new Event('batch-success'));
      if(batch.length===1&&records.has(batch[0].code))inspect(records.get(batch[0].code));
      $('queueList').scrollTop=0;
    }
  }catch(e){
    $('bomDialog').inert=false;
    if($('bomDialog').open)$('bomDialog').close();
    libraryError=e.message+' · 请刷新库确认当前状态';readOnly=true;
    lock(false);invalidate();notify(libraryError);
  }
}

$('btnImport').onclick=()=>prepare(false);
$('btnPreview').onclick=()=>{
  if(running&&preview){
    stopChecks=true;$('btnPreview').disabled=true;setHint('等待当前请求结束…');return;
  }
  prepare(true);
};
$('btnCloseQueue').onclick=()=>{
  const list=$('queueList');list.hidden=!list.hidden;
  $('btnCloseQueue').textContent=list.hidden?'展开明细':'收起明细';
  $('btnCloseQueue').setAttribute('aria-expanded',String(!list.hidden));
};
function resetView(){
  view=filter='all';$('searchInput').value='';setPressed('statusSeg','st',filter);
}
function visible(){
  const term=$('searchInput').value.toLowerCase().trim();
  const scoped=view==='batch'?new Set(batch.map(j=>j.code)):null;
  const items=[...records.values()].filter(i=>(scoped?scoped.has(i.code):view==='all'||kind(i)===view)&&(filter==='all'||filter===i.state)&&
    [i.code,i.model,i.package,i.value,i.maker,i.group,i.fp,...Object.values(i.specs||{})].join(' ').toLowerCase().includes(term));
  if(sort)items.sort((a,b)=>sort*a.code.localeCompare(b.code,'en',{numeric:true}));
  return items;
}
function clearChecked(){
  checked.clear();anchor=null;
}
function updateChecked(){
  const boxes=all('#partsBody input:not(:disabled)');
  let n=0;
  for(const box of boxes){
    box.checked=checked.has(box.closest('tr').dataset.code);
    if(box.checked)n++;
  }
  $('checkAll').disabled=!boxes.length;
  $('checkAll').checked=!!n&&n===boxes.length;
  $('checkAll').indeterminate=n>0&&n<boxes.length;
  $('bulk').hidden=!checked.size||view==='history';
  $('bulkInfo').textContent='已勾选 '+checked.size+' 颗'+(checked.size>n?'（含隐藏 '+(checked.size-n)+' 颗）':'');
}
function check(code,value,range){
  const codes=visible().map(i=>i.code);
  const start=codes.indexOf(anchor),end=codes.indexOf(code);
  const group=range&&start>=0&&end>=0?codes.slice(Math.min(start,end),Math.max(start,end)+1):[code];
  for(const key of group)value?checked.add(key):checked.delete(key);
  if(!range||start<0)anchor=code;
  updateChecked();
}
$('checkAll').onchange=e=>{
  for(const i of visible()){

    if(e.target.checked)checked.add(i.code);
    else checked.delete(i.code);
  }
  anchor=null;updateChecked();
};
$('uncheck').onclick=()=>{clearChecked();updateChecked()};
$('exportProject').onclick=()=>{
  if(running||!checked.size||readOnly)return;
  const codes=[...checked], source=path;
  const invalid=codes.filter(code=>!records.get(code)?.revision||records.get(code).assetIssue);
  if(invalid.length){
    dialog('请先核对器件库',[element('p','以下器件文件缺失或与入库记录不一致，请刷新并检查。'),
      element('pre',invalid.join('  '),'project-parts mono')],'关闭');
    return;
  }
  const selected=Object.fromEntries(codes.map(c=>[c,records.get(c).revision]));
  const shown=new Set(visible().map(i=>i.code));
  const hidden=codes.filter(code=>!shown.has(code));
  const parts=codes.map(code=>[code,records.get(code).model,shown.has(code)?'':'筛选外'].filter(Boolean).join('  '));
  const scope=hidden.length?'含 '+hidden.length+' 颗筛选外器件，请核对完整清单。':'仅导出本次勾选的器件。';
  dialog('导出项目库 · '+codes.length+' 颗',[element('p',scope),
    element('pre',parts.join('\n'),'project-parts mono'),
    element('p','自动新建子目录，包含 OLB、PCB 封装与焊盘、器件清单和校验值。不会更改当前库或复制个人 CIS 数据库。'),
    element('p','器件属性包含料号和厂商资料，分享前请确认授权。')],'选择保存位置',async()=>{
    lock(true);setHint('正在为所选器件创建独立项目库…');
    try{
      const result=await api('export',{library:source,selected});
      if(result.cancelled)return;
      const copy=action('复制目录',async()=>{
        try{await navigator.clipboard.writeText(result.path);copy.textContent='已复制'}
        catch{copy.textContent='请选中上方目录复制'}
      });
      dialog('项目库已导出',[element('strong',result.parts+' 颗器件 · '+result.footprints+' 种封装'),
        element('p',result.path,'export-path mono'),copy,
        element('p','在 Capture 的 Place Part 中添加 '+result.library+'。Allegro 的 psmpath 和 padpath 都要包含子目录 pcb。')],'完成');
    }catch(e){dialog('项目库未导出',[element('p',e.message),element('p','已保留勾选和原库。请检查后重试。')],'关闭')}
    finally{lock(false)}
  });
};
$('copyBatch').onclick=async()=>{
  const codes=[...checked];
  try{await navigator.clipboard.writeText(codes.join('\r\n'));notify('已复制 '+codes.length+' 个料号')}
  catch{dialog('请手动复制料号',[element('pre',codes.join('\n'))],'关闭')}
};
const groupButtons=new Map();
const favorites=['resistor','capacitor','inductor','ic','diode','transistor','conn'];
function categoryButton(key){
  const b=action('',()=>changeTab(key),'nav-item');
  const label=element('span',groups[key],'nav-left');
  label.prepend(partIcon(key));
  b.append(label,element('span','0','count-pill'));return b;
}
for(const key of Object.keys(groups)){
  const b=categoryButton(key);
  b.dataset.view=key;
  $('allGroups').before(b);groupButtons.set(key,b);
}
$('allGroups').onclick=()=>{
  const grid=element('div','','group-picker');
  for(const [key,item] of groupButtons){
    const b=categoryButton(key);b.dataset.pick=key;
    const n=item.lastChild.textContent;
    b.lastChild.textContent=n;b.disabled=n==='0';
    b.classList.toggle('active',key===view);
    b.onclick=()=>{$('modal').close();changeTab(key)};
    grid.append(b);
  }
  dialog('器件分类',[grid],'关闭');
};
function automatic(){
  const used=new Set([...records.values()].map(kind));
  return [...new Set([...favorites,...used])].filter(k=>used.has(k)).slice(0,7);
}
$('editGroups').onclick=()=>{
  const grid=element('div','','group-picker edit-groups');
  const boxes=[];
  let auto=pinned===null;
  const note=element('p','','setting-note');
  function update(){
    note.textContent=auto?'自动显示库中常用的前 7 类。':'已选 '+boxes.filter(b=>b.checked).length+' 类。隐藏分类的器件仍在“全部器件”中。';
  }
  function choose(keys){
    auto=keys===null;
    for(const b of boxes)b.checked=(keys??automatic()).includes(b.value);
    update();
  }
  for(const [key,b] of groupButtons){
    const label=element('label'),box=element('input');
    box.type='checkbox';box.value=key;box.onchange=()=>{auto=false;update()};
    boxes.push(box);
    label.append(box,partIcon(key),element('span',groups[key]),element('small',b.lastChild.textContent,'count-pill'));
    grid.append(label);
  }
  choose(pinned);
  const tools=element('div','','tools');
  tools.append(action('全选',()=>choose(Object.keys(groups))),action('清空',()=>choose([])),action('恢复自动',()=>choose(null)));
  dialog('编辑侧栏分类',[tools,grid,note],'保存',()=>{
    if($('accept').disabled)return false;
    const groups=auto?null:boxes.filter(b=>b.checked).map(b=>b.value);
    $('accept').disabled=true;
    window.appearance.save({groups}).then(()=>{
      pinned=groups;
      if(groupButtons.has(view)&&!(pinned??automatic()).includes(view))resetView();
      renderTable();$('modal').close();notify('侧栏分类已保存');
    }).finally(()=>{$('accept').disabled=false}).catch(()=>{note.textContent='保存失败，请检查目录权限。'});
    return false;
  });
};

function renderTable(){
  const counts=new Map();
  for(const i of records.values())counts.set(kind(i),(counts.get(kind(i))||0)+1);
  $('cntAll').textContent=records.size;
  $('cntHist').textContent=sessions.length;
  const first=pinned??automatic();
  for(const [key,b] of groupButtons){
    b.lastChild.textContent=counts.get(key)||0;
    b.hidden=!first.includes(key);
  }
  updateBanner();
  all('[data-view]').forEach(b=>b.classList.toggle('active',b.dataset.view===view));
  const hiddenGroup=groupButtons.get(view)?.hidden;
  $('allGroups').classList.toggle('active',!!hiddenGroup);
  $('allGroups').querySelector('.nav-left').lastChild.textContent=hiddenGroup?groups[view]:'更多分类';
  const history=view==='history';
  $('historyView').hidden=!history;
  $('tableScroll').hidden=$('tableToolbar').hidden=history;
  if(history){
    $('bulk').hidden=true;
    const entries=sessions.map(({time,path,rows},index)=>{
      const entry=element('div','','hist-item');
      entry.append(element('b',time+'　'+counters(rows)),element('div',path,'hist-sub'));
      if(!index&&!preview&&!readOnly&&queue.codes.length)entry.append(action('继续 '+queue.codes.length+' 颗',confirmResume));
      for(const j of rows){
        const line=action('',()=>showJob(j),'history-part');
        line.append(partIcon(model(j.code).group),element('b',j.code,'mono'),element('span',model(j.code).model),badge(j.state));
        entry.append(line);if(j.message)entry.append(element("div",j.message,"hist-sub"));
      }
      return entry;
    });
    $('historyView').replaceChildren(...(entries.length?entries:[element('p','当前窗口还没有导入记录。')]));
    return;
  }
  const items=visible();
  $('btnClearSearch').hidden=!$('searchInput').value;
  $('emptyState').hidden=!!items.length;
  $('emptyState').textContent=records.size?'找不到匹配器件，请调整筛选或清除搜索。':'当前库为空，输入 C 编号开始导入。';
  $('tableSummary').textContent=(view==='batch'?'本批 ':'')+items.length+' 项';
  $('partsBody').replaceChildren(...items.map(i=>{
    const row=element('tr');row.dataset.code=i.code;
    const name=element('td');name.append(element('span',i.model,'part-main'),element('span',i.model===i.value?i.maker:i.value,'part-sub'));
    name.className='model-cell';name.prepend(partIcon(i.group));
    const s=element('td');s.append(badge(i.state));
    const reviews=[i.assetIssue,i.symbolReview,i.review].filter(Boolean).join(' · ');
    const tail=element('td');tail.innerHTML=icon(reviews?'triangle-alert':'chevron-right');tail.title=reviews||'查看详情';
    const cell=element('td',i.code,'mono');
    const box=element('input');
    box.type='checkbox';box.tabIndex=-1;box.setAttribute('aria-label','勾选 '+i.code);
    box.onclick=e=>{e.stopPropagation();check(i.code,box.checked,e.shiftKey)};
    cell.prepend(box);

    row.append(cell,name,element('td',i.package),element('td',i.group),s,tail);
    for(const td of row.cells)if(!td.title)td.title=td.innerText;
    row.onfocus=()=>{if(selected!==i.code)inspect(i)};
    row.onclick=()=>{row.focus();inspect(i,true)};
    row.onkeydown=e=>{
      if(e.target!==row)return;
      if(e.key==='Enter')inspect(i,true);
      if(e.key===' '){e.preventDefault();check(i.code,!checked.has(i.code),e.shiftKey)}
    };
    return row;
  }));
  updateChecked();
  inspect(items.find(i=>i.code===selected)||items[0]);
}
function inspect(item,open=false){
  if(selected!==item?.code)$('inspectorBody').scrollTop=0;
  selected=item?.code;
  const current=records.get(selected);
  for(const row of $('partsBody').rows){
    const match=row.dataset.code===selected;
    row.setAttribute('aria-selected',String(match));row.tabIndex=match?0:-1;
  }
  if(!$('partsBody').querySelector('[tabindex="0"]')&&$('partsBody').rows.length)$('partsBody').rows[0].tabIndex=0;
  $('inspCode').textContent=selected||'';
  $('inspStatus').textContent=item?(current?status[current.state]:'待导入'):'';
  $('inspStatus').className='badge '+(current?.assetIssue?'b-failed':current?.state==='added'?'b-added':current?.state==='reused'?'b-reused':'b-wait');
  $('inspName').textContent=item?.model||'请选择器件';
  $('openModel').disabled=!item?.fp||!!item.template;
  $('openModel').title=item?.template?'模板仅复用符号和焊盘，未取得这个料号的 3D 模型':'首次加载会联网读取外观模型';
  $('openModel').onclick=$('openModel').disabled?null:()=>openModelViewer(item,api);
  $('probe').disabled=!item?.symbol?.length;
  $('probe').onclick=item?()=>openPinMap(item):null;
  $('inspSub').textContent=item?.assetIssue||item?.maker||'';
  $('inspSub').title=$('inspSub').textContent;
  for(const id of ['btnCopyCode','pdf','product','save'])$(id).disabled=!item;
  $('inspGlyph').replaceChildren(partIcon(item?.group));
  $('cadCanvas').classList.toggle('sch',!pcb);
  const drawing=item&&renderGeometry(item,pcb);
  $('cadCanvas').replaceChildren(drawing||(item?action('读取在线焊盘',()=>showJob({code:item.code})):element('span','暂无预览')));
  zoom(1);
  const props=item?[['符号复核',item.symbolReview],['工艺复核',item.review],['器件值',item.value],['封装',item.package],['厂商',item.maker],['立创编号',item.code],['焊盘数量',item.pads?.filter(p=>p[6]!=='HOLE').length],['定位孔',item.pads?.filter(p=>p[6]==='HOLE').length],['PCB 封装',item.fp],...Object.entries(item.specs||{})]:[];
  if(item?.modelHost)props.push(['模型来源',item.modelHost]);
  $('inspMeta').replaceChildren(...props.filter(([,v])=>v).flatMap(([k,v])=>[element('dt',k),element('dd',v,k.endsWith('复核')?'warning':'')]));
  if(open&&compact.matches)drawer('inspector');
}
for(const id of ['inspector','sidebar']){
  const close=action('',()=>drawer(),'drawer-close btn-secondary');
  close.setAttribute('aria-label','关闭面板');close.innerHTML=icon('x');
  $(id).prepend(close);
}
function drawer(name){
  if(name&&!returnTo)returnTo=document.activeElement;
  document.querySelector('.main-col').inert=!!name;
  document.querySelector('.topbar').inert=!!name;
  for(const id of ['inspector','sidebar']){
    const expanded=id===name;
    $(id).classList.toggle('open',expanded);
    $(id).inert=!expanded&&(!!name||(id==='sidebar'?small.matches:compact.matches));
  }
  $('backdrop').classList.toggle('show',!!name);
  if(name)$(name).querySelector('.drawer-close').focus();
  else if(returnTo){returnTo.focus();returnTo=null}
}
function syncHudTelemetry(){
  if(!window.jtcHud)return;
  const env=libraryError?'库异常':readOnly?'只读':personal?'CIS 就绪':'独立库';
  const failCount=batch.filter(j=>['failed','pending'].includes(j.state)).length;
  window.jtcHud.setTelemetry({
    count:records.size,
    env,
    alertText:failCount?'异常 '+failCount:libraryError?'体检异常':'',
    onAlert:()=>{
      if(failCount)$('recentFailures').click();
      else $('health').click();
    },
  });
}
function bindDesktopHud(){
  if(!window.jtcHud)return;
  window.jtcHud.bindCommand({
    findPart:code=>records.get(code),
    countMatches:dec=>{
      const norm=v=>String(v||'').replace(/\s+/g,'').replace('μ','µ').toLowerCase();
      const targets=[dec.r,dec.c].filter(Boolean).map(norm);
      let n=0;
      for(const p of records.values()){
        const vals=[p.value,p.specs?.Resistance,p.specs?.Capacitance].filter(Boolean).map(norm);
        if(vals.some(v=>targets.includes(v)))n++;
      }
      return n;
    },
    onSelectPart:part=>{
      changeTab('all');inspect(part,true);
      const row=$('partsBody').querySelector('[aria-selected="true"]');
      row?.scrollIntoView({block:'nearest'});
    },
    onEnqueue:text=>{
      const t=text.trim();
      if(!t||running||readOnly)return;
      if(/^https?:\/\//i.test(t)){
        const id=pageId(t);
        if(id){input.value='https://item.szlcsc.com/'+id+'.html';identifyPage();return}
        setHint('请单独粘贴国内立创商城数字详情链接。',true);return;
      }
      if(isTable(t)){openBom(t);return}
      collect(t);input.focus();
    },
    onOpenMarking:text=>openMarking(text),
    onSearch:text=>{$('searchInput').value=text;changeTab('all');$('searchInput').focus()},
  });
  syncHudTelemetry();
}
if(window.jtcHud)bindDesktopHud();
else document.addEventListener('jtc-hud-ready',bindDesktopHud,{once:true});
function render(){
  const parts=path.split('\\');
  $('targetPathText').textContent=path.length>34&&parts.length>3?[parts[0],'…',...parts.slice(-2)].join('\\'):path;
  $('targetPathText').title=path;
  $('pathLabel').textContent=path?(personal?'个人 CIS':'独立库'):'请重选目标库';
  renderTokens();renderTable();drawer();syncHudTelemetry();
}
function changeTab(key){
  view=key;filter='all';setPressed('statusSeg','st',filter);
  $('searchInput').value='';drawer();renderTable();
}
for(const node of all('[data-ico]'))node.innerHTML=icon(node.dataset.ico);
for(const [id,key] of Object.entries({icoFolderTop:'folder',btnSideToggle:'list',btnSettings:'settings',btnClearSearch:'x'}))$(id).innerHTML=icon(key);
$('icoFolderTop').after(Object.assign(element('strong','个人 CIS'),{id:'pathLabel'}));
bind('guide',()=>api('guide'));
bind('marking',openMarking);
bind('health',async()=>{
  if(running)return;
  const result=element('div','','health-list');
  const intro=element('p','正在检查 16.6、库文件与索引…','health-intro');
  intro.setAttribute('role','status');
  const version='JTC '+$('health').dataset.version;
  dialog('环境与库体检 · '+version,[intro,result],'关闭');
  lock(true);
  let checks;
  try{checks=await api('health')}
  catch(e){intro.textContent=e.message;return}
  finally{lock(false)}
  if(!result.isConnected||!$('modal').open)return;
  const labels={pass:'通过',warn:'提醒',fail:'异常',info:'说明'};
  const colors={pass:'added',warn:'reused',fail:'failed',info:'wait'};
  const count=checks.filter(c=>c.level==='fail').length;
  const warnings=checks.filter(c=>c.level==='warn').length;
  const summaryCounts=[count&&count+' 项异常',warnings&&warnings+' 项提醒'].filter(Boolean).join(' · ');
  intro.textContent=(summaryCounts||'未发现阻断项')+' · 仅读取本机数据。未测试写入、联网或实际放件。';
  for(const {level,title,detail} of checks){
    const line=element('section');
    line.append(element('span',labels[level],'badge b-'+colors[level]),element('b',title),element('p',detail));
    result.append(line);
  }
  const tools=element('div','','preset-list');
  const summary=[version+' · 本机体检',...checks.map(c=>c.title+'  '+labels[c.level])].join('\n');
  const copyResult=action('复制脱敏摘要',safe(()=>copy(summary)));
  copyResult.title='仅复制检查项和状态，省略路径、料号和型号';
  if(checks.some(c=>(c.title==='Cadence 16.6'&&['warn','fail'].includes(c.level))||
                    (c.title==='库目录'&&c.level==='fail'))){
    const choose=action('指定 16.6 安装目录',safe(async()=>{
      if(running)return;
      lock(true);choose.disabled=true;
      try{
        const state=await api('cadence');
        if(state.cancelled)return;
        $('modal').close();
        const previousPreview=preview?batch:null;
        loadState(state);
        if(previousPreview)batch=previousPreview;
        render();renderQueue();
        notify('已为本次运行指定 16.6。未更改系统环境。');
      }catch(e){intro.textContent=e.message}
      finally{lock(false);choose.disabled=false}
    }));
    result.append(element('p','请选择可信的 Cadence 安装目录，里面应有 tools 文件夹。选择只在本次运行生效。','health-intro'));
    tools.append(choose);
  }
  tools.append(copyResult,action('查看教程',safe(()=>api('guide'))));
  result.append(tools);
});
const retryableDownloads=new Set(['NETWORK','SERVICE','TEMPORARY','LIMIT','ACCESS']);
bind('recentFailures',async()=>{
  const rows=await api('failures');
  if(!rows.length){
    dialog('失败记录',[element('p','还没有预览或导入失败的记录。')],'关闭');
    return;
  }
  const grouped=new Map();
  for(const row of rows){
    if(!grouped.has(row.code))grouped.set(row.code,[]);
    grouped.get(row.code).push(row);
  }
  const entries=[...grouped].map(([code,history])=>{
    const local=records.get(code);
    const pending=history.some(r=>r.kind==='PENDING');
    const group=pending||local?.assetIssue?'待核对':local?'本库已有':
      retryableDownloads.has(history[0].kind)?'下载异常':'待核对';
    const note=pending?'曾有 CIS 待同步，请先体检':local?.assetIssue?'本库文件异常，请先体检':group;
    return {code,history,group,note};
  });
  const tools=element('div','','failure-tools'),tabs=element('div','','seg');
  const search=element('input'),list=element('div','','failure-list'),hint=element('small');
  const instructions='本机跨库记录，按最近一次失败归类。填入后请先预检，不会自动联网或写库。';
  search.type='search';search.placeholder='查料号或错误码';search.setAttribute('aria-label',search.placeholder);
  search.onkeydown=e=>{if(e.key==='Enter')e.preventDefault()};
  hint.setAttribute('role','status');
  let filter='全部',retry=[];
  function fill(codes){
    if(running||readOnly)return;
    const draft=[...tokens,...splitCodes(input.value)];
    if(draft.some(c=>!valid(c))){
      hint.textContent='请先处理输入框里的链接或无效料号，原输入已保留。';return;
    }
    if(new Set([...draft,...codes]).size>100){
      hint.textContent='合并后超过 100 颗。请先筛选或逐颗填入，原输入已保留。';return;
    }
    if(!collect([input.value,...codes].join(' ')))return;
    $('chipFeedback').dataset.stale='1';renderTokens();
    $('modal').close();drawer();input.focus();
  }
  const addBatch=action('',()=>fill(retry));
  const when=r=>new Date(r.time).toLocaleString()+' · '+(r.action==='preview'?'预览':'导入');
  function draw(){
    const q=search.value.trim().toUpperCase();
    const matches=entries.filter(e=>e.code.includes(q)||e.history[0].kind.includes(q));
    const shown=matches.filter(e=>filter==='全部'||filter===e.group);
    for(const b of tabs.children){
      const key=b.dataset.group;
      b.textContent=key+' '+(key==='全部'?matches.length:matches.filter(e=>e.group===key).length);
      b.setAttribute('aria-pressed',String(filter===key));
    }
    retry=shown.filter(e=>e.group==='下载异常').map(e=>e.code);
    addBatch.textContent='填入下载异常 · '+retry.length;
    addBatch.disabled=readOnly||!retry.length;
    hint.textContent=instructions;
    list.replaceChildren(...shown.map(({code,history,note})=>{
      const row=history[0],item=element('section');
      const add=action('填入料号',()=>fill([code]));
      add.disabled=readOnly;
      item.append(element('b',code,'mono'),element('small',note),add,
        element('small',when(row),'failure-time'),element('p','['+row.kind+'] '+row.reason));
      if(history.length>1){
        const prior=element('details');
        prior.append(element('summary','另有 '+(history.length-1)+' 次记录'),
          ...history.slice(1).map(r=>element('p',when(r)+' · ['+r.kind+'] '+r.reason)));
        item.append(prior);
      }
      return item;
    }));
    if(!shown.length)list.append(element('p','此筛选下没有匹配记录。'));
    list.scrollTop=0;
  }
  for(const key of ['全部','下载异常','待核对','本库已有']){
    const b=action(key,()=>{filter=key;draw()},'');
    b.dataset.group=key;tabs.append(b);
  }
  tools.append(search,addBatch);
  search.oninput=draw;draw();
  dialog('失败记录 · '+entries.length+' 颗 / '+rows.length+' 次',[hint,tabs,tools,list],'关闭');
});
bind('folder',()=>api('folder'));
bind('refresh',()=>execute('refresh'));
bind('personal',()=>execute('personal'));
bind('btnChangePath',()=>dialog('切换目标库',[element('p','当前库 · '+path),element('p','只选择空目录或由本工具创建的器件库。切换后不搬移已有器件，独立目录不更新个人 CIS。')],'选择目录',()=>{execute('choose')}));
bind('cis',async()=>{
  $('cis').disabled=true;
  try{
    await api('cis');
    notify('请切到新开的 Capture 窗口，打开原理图页按 Z。左侧应显示 JLC_Personal_166。');
  }finally{$('cis').disabled=running||!personal||readOnly}
});
for(const op of ['pdf','save','product'])bind(op,async()=>{
  const code=selected;
  $(op).disabled=true;
  try{const res=await api(op,{code});if(res.saved)notify('已保存到 '+res.saved)}
  finally{$(op).disabled=false}
});

function showDiagnostics(rows,stage){
  // Keep free-form messages and model data out of the shareable report.
  const counts=new Map();
  for(const row of rows){
    const label=reviewStatus(row)+(errorCodes.has(row.kind)?' ['+row.kind+']':'');
    counts.set(label,(counts.get(label)||0)+1);
  }
  const summary=['JTC '+$('health').dataset.version+' · '+stage+' · '+rows.length+' 项',
    ...Array.from(counts,([label,n])=>label+' × '+n)].join('\n');
  const text=element('pre',summary);
  const full=element('input');
  full.type='checkbox';
  const option=element('label','','diagnostic-mode');
  option.append(full,'显示完整日志（可能含料号、路径和项目资料，请勿公开）');
  full.onchange=()=>{
    text.textContent=full.checked?rows.map(r=>
      [r.code,reviewStatus(r),r.message].filter(Boolean).join(' ')).join('\n\n'):summary;
    $('accept').textContent=full.checked?'复制完整日志':'复制脱敏摘要';
  };
  dialog('诊断摘要',[element('p','默认仅含版本、阶段、状态、数量和错误码。不会自动发送。'),option,text],
    '复制脱敏摘要',safe(()=>copy(text.textContent)));
}
bind('copylog',()=>showDiagnostics(batch,preview?'预检':'导入'));
function zoom(value){
  scale=Math.max(.5,Math.min(4,value));
  $('zoom').textContent=Math.round(scale*100)+'%';
  const svg=$('cadCanvas').querySelector('svg');
  if(svg)svg.style.width=svg.style.height=scale*100+'%';
}
bind('zoom',()=>zoom(1));bind('zoomIn',()=>zoom(scale+.25));bind('zoomOut',()=>zoom(scale-.25));
bind('expand',()=>{
  const svg=$('cadCanvas').querySelector('svg');
  if(svg)dialog(selected+' · '+(pcb?'焊盘':'原理图'),[svg.cloneNode(true)],'关闭');
});
$('cadCanvas').addEventListener('wheel',e=>{e.preventDefault();zoom(scale+Math.sign(-e.deltaY)*.25)},{passive:false});
$('btnCopyCode').onclick=async()=>{try{await navigator.clipboard.writeText(selected);notify('已复制 '+selected)}catch{notify('当前料号 '+selected)}};
$('btnInspToggle').onclick=()=>drawer('inspector');
$('btnSideToggle').onclick=()=>drawer('sidebar');
$('backdrop').onclick=()=>drawer();
for(const b of all('[data-view]'))b.onclick=()=>changeTab(b.dataset.view);
for(const b of all('[data-cad]'))b.onclick=()=>{const next=b.dataset.cad==='pcb';const changed=next!==pcb;pcb=next;setPressed('cadSeg','cad',b.dataset.cad);inspect(records.get(selected)||catalog.get(selected));if(changed)window.jtcHud?.wipeCad(!pcb)};
for(const b of all('[data-st]'))b.onclick=()=>{filter=b.dataset.st;setPressed('statusSeg','st',filter);renderTable()};
$('searchInput').oninput=renderTable;
$('btnClearSearch').onclick=()=>{$('searchInput').value='';renderTable();$('searchInput').focus()};
$('sortCode').onclick=()=>{sort=sort===1?-1:1;$('sortCode').parentElement.setAttribute('aria-sort',sort===1?'ascending':'descending');$('sortCode').querySelector('span').textContent=sort===1?'↑':'↓';renderTable()};
document.addEventListener('keydown',e=>{
  if(e.isComposing||$('modal').open||$('bomDialog').open||$('modelDialog').open||!$('exitView').hidden)return;
  if(e.key==='Escape'){drawer();return}
  if(returnTo||e.target.tagName==='INPUT'||e.altKey||e.ctrlKey||e.metaKey||view==='history')return;
  if(e.key==='/'){e.preventDefault();$('searchInput').focus()}
  if(!['ArrowUp','ArrowDown'].includes(e.key)||!e.target.closest('tbody'))return;
  const items=visible();if(!items.length)return;
  e.preventDefault();
  const idx=items.findIndex(i=>i.code===selected);
  inspect(items[Math.max(0,Math.min(items.length-1,idx+(e.key==='ArrowUp'?-1:1)))]);
  $('partsBody').querySelector('[aria-selected="true"]')?.focus();
});
compact.addEventListener('change',()=>drawer());
small.addEventListener('change',()=>drawer());
readOnly=true;lock(true);
window.appearance.ready.then(()=>{running=false;execute('state')});
setInterval(()=>api('ping').catch(()=>notify('本地服务已关闭，请重新打开导入工具',true)),25000);
