'use strict';

// A spreadsheet is reviewed separately from the draft in the C-number input.
let review=null, stopChecks=false;
function isTable(text){
  const first=text.trimStart().split(/[\r\n]/,1)[0];
  return text.includes('\t')||/^(?:立创|嘉立创|lcsc|jlcpcb)/i.test(first)||
    (/[;,]/.test(first)&&!splitCodes(first).every(valid));
}
function canSubmit(row){return row.state==='ready'||row.state==='existing'}
function problemRow(row){return ['blocked','pending','failed','unchecked','paused'].includes(row.state)}
function reviewStatus(row){
  if(row.needsRatings&&row.state==='blocked')return '待核额定参数';
  if(row.manualRatings&&canSubmit(row))return '人工已核';
  if(row.missing&&row.state==='existing')return '本库选定';
  if(row.missing&&!row.code)return row.choices?.length?'待选定':'待补号';
  return row.state==='ready'&&row.item?.template?'已选模板':status[row.state];
}
function reviewBadge(row){
  const el=badge(row.state);
  if(row.needsRatings&&row.state==='blocked')el.className='badge b-wait';
  if(row.needsRatings)el.textContent=reviewStatus(row);
  if(row.missing){
    el.textContent=reviewStatus(row);
    if(!row.code)el.className='badge '+(row.choices?.length?'b-template':'b-wait');
  }
  if(row.state==='ready'&&row.item?.template){el.textContent=reviewStatus(row);el.className='badge b-template'}
  return el;
}
function canOfferTemplate(row){
  return row.kind==='NO_MODEL'&&['blocked','failed'].includes(row.state)&&!records.has(row.code);
}
function templateButton(row){
  const button=action('查商城',safe(()=>chooseTemplate(row)),'match-template btn-secondary btn-xs');
  button.title='核对商城资料，查看本库可选的阻容模板';
  button.disabled=running||readOnly;
  return button;
}
function approveTemplate(row,item){
  const same=review?.rows.includes(row)&&!review.submitted;
  const target=same?row:{code:row.code};
  compareModel(target,item);
  if(!canSubmit(target))return;
  catalog.set(target.code,item);
  if(!same){
    rememberReview([target],false);
    review.keepDraft=true;
    openReview(review.rows,false);
  }else{
    review.selected=target;
    review.onlyIssues=false;
    paintReview();
    if(preview&&batch===review.rows){
      renderTokens();renderQueue();inspect(item);
      setHint('已选用 '+item.template+' 的图形，尚未写入。可在核对单中取消。');
    }
  }
}
async function chooseTemplate(row){
  if(running||readOnly||!canOfferTemplate(row))return;
  const panel=element('div','','template-panel');
  const message=element('p','正在核对商城资料及本库封装…','template-note');
  message.setAttribute('role','status');
  panel.append(message);
  dialog('缺少在线模型 · '+row.code,[panel],'关闭');
  const active=()=>panel.isConnected&&$('modal').open;
  const links=element('div','','preset-list');
  function link(op,label){
    const b=action(label,async()=>{
      b.disabled=true;
      try{await api(op,{code:row.code})}
      catch(e){message.textContent=e.message}
      finally{b.disabled=false}
    });
    links.append(b);
  }
  link('product','国内商城');
  panel.append(links);
  let result;
  try{result=await api('templates',{code:row.code})}
  catch(e){if(active())message.textContent=e.message;return}
  if(!active())return;
  const {card,options}=result;
  if(card.code!==row.code||!card.model){
    message.textContent=card.notice||'未取得与料号匹配的资料，请到立创商城核对。';
    return;
  }
  const props=card.props;
  const headline=element('div','','template-product');
  headline.append(element('strong',card.model),
    element('span',[card.maker,props.Package,props['Spec Resistance']||props['Spec Capacitance'],
      props['Spec Tolerance'],props['Spec Voltage Rating']].filter(Boolean).join(' · ')));
  panel.prepend(headline);
  if(props.Datasheet)link('pdf','目标料号数据手册');
  const mismatch=compareSpecs(row,options[0]||{model:card.model}).conflict;
  if(mismatch){
    message.textContent='BOM '+mismatch+'。请核对料号后再试。';
    return;
  }
  if(!options.length){
    message.textContent='商城有这个料号，但未找到可用模板。仅支持手册齐全、有同封装原件和完整焊盘预览的两脚贴片电阻或陶瓷电容。';
    return;
  }
  message.textContent='商城已收录该料号，模型服务未提供图形。仅借用下方符号和封装，型号及参数取自目标料号。';
  const choose=element('select');
  choose.setAttribute('aria-label','选择符号和封装的来源');
  for(const item of options){
    const donor=records.get(item.template);
    choose.add(new Option([item.template,donor?.model].filter(Boolean).join(' · ')));
  }
  const from=element('label','','template-source');
  const source=element('div');
  source.append(options.length>1?choose:element('span',choose.options[0].text,'mono'));
  const footprint=element('small','','mono');
  source.append(footprint);
  from.append(element('b','图形来源'),source);
  const drawings=element('div','','template-drawings');
  const size=element('div','','template-size');
  const agree=element('label','','template-ack');
  const ack=element('input');
  ack.type='checkbox';ack.id='templateAck';
  agree.append(ack,element('span','我已对照手册核对两脚定义、焊盘尺寸和间距，确认借用此模板。'));
  panel.append(from,drawings,size,agree);
  const selected=()=>options[choose.selectedIndex];
  function draw(){
    const item=selected();
    footprint.textContent=item.fp;
    ack.checked=false;$('accept').disabled=true;
    const symbol=element('div','','review-symbol'),pads=element('div','','review-pad');
    symbol.append(renderGeometry(item,false));pads.append(renderGeometry(item,true));
    drawings.replaceChildren(symbol,pads);
    wireDiagrams(drawings,pinPairs(item),pin=>highlightPin(drawings,pin));
    const [a,b]=item.pads, [w,h]=a[4]%180?[a[3],a[2]]:[a[2],a[3]];
    size.textContent='单个焊盘 '+toMM(w)+' × '+toMM(h)+' mm　中心距 '+toMM(Math.hypot(a[0]-b[0],a[1]-b[1]))+' mm';
  }
  choose.onchange=draw;
  ack.onchange=()=>{$('accept').disabled=!ack.checked};
  $('accept').textContent='加入核对单';
  $('cancel').hidden=false;
  $('dialogForm').onsubmit=e=>{
    e.preventDefault();
    if(!ack.checked||!selected())return;
    $('modal').close();
    approveTemplate(row,selected());
  };
  draw();
}
function markingNote(row){
  const c=row.candidate;
  if(!c)return row.marking||'';
  return (row.useMark?'按标码核对 · ':'若为标码 · ')+c.raw+' → '+c.label;
}
function compareSpecs(row,item){
  const match=[],unknown=[],conflicts=[];
  if(item.assetIssue)conflicts.push(item.assetIssue);
  const refGroup={R:'电阻',C:'电容',L:'电感'}[row.refKind];
  if(refGroup&&['电阻','电容','电感'].includes(item.group)&&refGroup!==item.group)
    conflicts.push('位号对应'+refGroup+'，实际为'+item.group+'，请检查原表');
  if(row.mpn){
    if(row.mpn.toUpperCase()!==(item.model||'').trim().toUpperCase()){
      conflicts.push(item.model?'型号不一致，原表为 '+row.mpn:'实际型号缺失，无法核对');
    }else match.push('型号');
  }
  if(item.specConflict)conflicts.push('器件值与商城规格冲突，请核实源资料');
  if(item.packageConflict)conflicts.push('模型封装与商城封装不一致，请核实源资料');
  if(row.unrated)unknown.push(row.unrated);
  for(const [label,field,key] of [['器件值','value','nominal'],['封装','package','size'],
                                 ['额定电压','voltage','voltage'],['精度','tolerance','tolerance']]){
    if(!row[field])continue;
    const expected=key==='nominal'&&row.useMark?row.candidate.nominal:row[key];
    if(field==='package'&&!expected&&row.package.toUpperCase()===item.package?.toUpperCase())match.push(label);
    else if(!expected||!item[key])unknown.push(label);
    else if(expected===item[key])match.push(label);
    else conflicts.push(label+'不一致 · 原表 '+row[field]+'，实际 '+item[field]);
  }
  const summary=[match.length?match.join('、')+'一致':'',unknown.length?'未自动核对'+unknown.join('、'):''].filter(Boolean).join(' · ');
  return {conflict:conflicts.join(' · '),summary,unknown:unknown.length};
}
function localChoices(row){
  // Only explicitly missing codes. No fuzzy part names, no use of the online preview cache.
  const value=row.useMark?row.candidate.nominal:row.nominal;
  const passive=['R','C'].includes(row.refKind)&&row.size&&value?.startsWith(row.refKind+':');
  if(!row.missing||(!row.mpn&&!passive)||/未解读|未按标码/.test(row.marking))return [];
  const ids=[];
  for(const item of records.values()){
    if(row.mpn&&row.mpn.toUpperCase()!==item.model?.trim().toUpperCase())continue;
    if(row.refKind&&item.nominal&&!item.nominal.startsWith(row.refKind+':'))continue;
    if(passive&&(item.nominal!==value||item.size!==row.size))continue;
    const check=compareSpecs(row,item);
    if(!check.conflict&&!check.unknown)ids.push(item.code);
  }
  return ids;
}
function chooseFromLibrary(info,row){
  if(!row.missing||review.submitted)return;
  if(row.code){
    const undo=action('撤销选定',()=>{
      Object.assign(row,{state:'blocked',code:'',item:null,checks:'',message:row.issue});
      paintReview();
    });
    undo.disabled=running;info.append(undo);
    return;
  }
  if(!row.choices?.length)return;
  const box=element('div','','library-choices');
  const select=element('select');
  select.setAttribute('aria-label','本库候选器件');
  for(const code of row.choices){
    const item=records.get(code);
    if(!item)continue;
    select.add(new Option([code,item.model,item.maker,item.voltage,item.tolerance&&'±'+item.tolerance].filter(Boolean).join(' · '),code));
  }
  const apply=action('',()=>{
    const code=select.value,item=records.get(code);
    if(running||!item||!localChoices(row).includes(code))return;
    row.code=code;
    compareModel(row,item);
    paintReview();
  });
  select.onchange=()=>{apply.textContent='采用 '+select.value};
  select.onchange();
  select.disabled=apply.disabled=running||!select.value;
  box.append(select,apply);
  info.append(box,element('p','选定只影响本次核对单，可导出。请核对品牌、额定参数和用途。'));
}
function compareModel(row,item){
  row.retryable=false;
  row.kind='';
  if(row.item!==item)row.manualRatings=false;
  row.item=item;
  row.state=records.has(row.code)?'existing':'ready';
  const result=compareSpecs(row,item);
  row.message=result.conflict;
  row.checks=result.summary;
  row.needsRatings=!result.conflict&&!!(row.unrated||(row.voltage&&!item.voltage)||(row.tolerance&&!item.tolerance));
  if(row.needsRatings){
    if(row.manualRatings)row.checks+=' · 额定参数已人工复核';
    else{
      row.message='额定参数不完整，请对照数据手册核实';
      row.retryable=!records.has(row.code)&&!item.template&&!row.unrated;
    }
  }
  if(row.message)row.state='blocked';
}
async function checkModels(rows,paint){
  stopChecks=false;
  let pause='';
  for(const row of rows){
    if(row.state!=='unchecked')continue;
    const local=records.get(row.code);
    if(!local&&(stopChecks||pause)){
      row.message=pause||'已停止，未请求此料号';
      continue;
    }
    if(!local){
      row.state='checking';row.message='';
      paint();
    }
    try{
      const request={text:row.code};
      if(row.voltage||row.tolerance||row.unrated)request.specs=true;
      if(row.needsRatings&&row.item?.sourceHash)request.recheck=row.item.sourceHash;
      const item=local||await api('preview',request);
      if(item.code!==row.code||(!local&&!item.sourceHash))throw Error('模型或库状态变化，请刷新后重试');
      if(request.recheck&&!local)item.modelHost=row.item.modelHost; // Same model bytes, only ratings refreshed.
      if(!local)catalog.set(row.code,item);
      compareModel(row,item);
    }catch(e){
      row.needsRatings=row.manualRatings=false;row.item=null;row.checks='';
      row.state='blocked';row.message=e.message;row.kind=e.kind;row.diagram=e.diagram;
      row.retryable=retryableDownloads.has(e.kind);
      if(e.pauseDownloads||['LIMIT','ACCESS'].includes(e.kind))pause='暂停新请求 · '+e.message;
    }
  }
}
function rememberReview(rows,bom){
  review={rows,bom,library:path,submitted:false,checked:!bom,onlyIssues:false,onlyChoices:false,selected:null,search:''};
  $('lastReview').hidden=false;
}
function forgetReview(){
  review=null;
  $('lastReview').hidden=true;
}
async function openBom(text){
  if(running||readOnly)return;
  if(new Blob([JSON.stringify({text})]).size>131072)return setHint('表格过大，请拆分后再粘贴。',true);
  lock(true);
  try{
    startReview(await api('bom',{text}));
  }catch(e){
    lock(false);setHint(e.message,true);
  }
}
function startReview(rows,sheet=''){
  for(const row of rows){
    row.state=row.skip?'skipped':row.issue?'blocked':'unchecked';
    row.message=row.issue;
    if(row.missing)row.choices=localChoices(row);
    if(row.state==='unchecked'&&records.has(row.code))compareModel(row,records.get(row.code));
  }
  lock(false);
  rememberReview(rows,true);
  review.sheet=sheet;
  openReview(rows,true);
}
async function openWorkbook(file){
  if(running||readOnly)return;
  if(!file.size||file.size>4*1024*1024)return setHint('请选择不超过 4 MB 的 XLSX 或复制所需单元格。',true);
  const upload=sheet=>postLocal('xlsx',file,{'Content-Type':'application/octet-stream',
    ...(sheet==null?{}:{'X-Sheet':String(sheet)})});
  lock(true);setHint('正在本机读取 Excel 工作簿…');
  try{
    const result=await upload();
    if(result.rows)return startReview(result.rows,result.sheet);
    lock(false);
    const list=element('div','','sheet-choices');
    const tip=element('p','只列出可见工作表。选择一张表在本机核对，预检前不会联网。');
    tip.setAttribute('role','status');
    result.sheets.forEach((name,index)=>{
      const select=action(name,async()=>{
        if(running)return;
        lock(true);list.inert=true;tip.textContent='正在本机读取 '+name+'…';
        try{
          const data=await upload(index);
          if(!$('modal').open||!list.isConnected)return;
          if(data.sheet!==name)throw Error('工作簿已变更，请重新选择文件。');
          $('modal').close();
          startReview(data.rows,name);
        }catch(e){tip.textContent=e.message;tip.classList.add('err')}
        finally{
          if(running)lock(false);
          list.inert=false;
        }
      },'btn-secondary');
      list.append(select);
    });
    dialog('选择 BOM 工作表',[tip,list],'取消');
    $('modal').addEventListener('close',()=>list.replaceChildren(),{once:true});
  }catch(e){lock(false);setHint(e.message,true)}
}
function openReview(rows,bom){
  if(review?.rows!==rows)rememberReview(rows,bom);
  $('reviewTitle').textContent=bom?'BOM 核对单'+(review.sheet?' · '+review.sheet:''):'批次核对单';
  $('reviewPath').textContent='目标库 · '+review.library;
  $('reviewSearch').value=review.search;
  $('reviewSearch').oninput=()=>{
    review.search=$('reviewSearch').value;
    paintReview();
    document.querySelector('.review-scroll').scrollTop=0;
  };
  $('reviewFilter').onclick=()=>{
    review.onlyChoices=false;
    review.onlyIssues=!review.onlyIssues;
    paintReview();
  };
  $('reviewMatches').onclick=()=>{
    review.onlyIssues=false;
    review.onlyChoices=!review.onlyChoices;
    paintReview();
  };
  $('reviewClose').onclick=()=>$('bomDialog').close();
  $('bomDialog').oncancel=e=>{if(running){e.preventDefault();$('reviewPause').click()}};
  $('reviewPause').onclick=()=>{
    stopChecks=true;
    $('reviewPause').disabled=true;
    $('reviewInfo').textContent='正在完成当前请求，后续新料号将标为未预检。';
  };
  $('reviewExport').onclick=exportReview;
  $('reviewReport').onclick=()=>showDiagnostics(rows,bom?'BOM 核对':'批量核对');
  const resumeChecks=async()=>{
    if(running||readOnly||review.submitted)return;
    for(const row of rows)if(row.retryable)row.state='unchecked';
    lock(true);
    try{await checkModels(rows,paintReview)}
    finally{
      review.checked=true;lock(false);paintReview();
      if(preview&&batch===rows)renderQueue();
    }
  };
  function confirmScope(action,eligible,proceed){
    const outside=rows.filter(row=>eligible(row)&&!review.visible.has(row)).length;
    if(!outside)return proceed();
    dialog('核对整批'+action+'范围',[element('p','当前筛选只改变显示。还有 '+outside+' 个未显示的料号将一同'+action+'。'),
      element('p','目标库 · '+review.library)],'整批'+action,()=>{
        // Close the confirmation before a request can raise its own dialog.
        queueMicrotask(proceed);
      });
  }
  $('reviewResume').onclick=()=>confirmScope('预检',r=>r.retryable||r.state==='unchecked',resumeChecks);
  $('reviewGo').onclick=()=>review.checked?
    confirmScope('导入',r=>r.state==='ready'||(!bom&&r.state==='existing'),()=>submitReviewed(rows,bom)):
    $('reviewResume').onclick();
  paintReview();
  $('bomDialog').showModal();
  document.querySelector('.review-scroll').scrollTop=0;
}
function submitReviewed(rows,bom){
  const accepted=rows.filter(j=>j.state==='ready'||(!bom&&j.state==='existing'));
  if(!accepted.length||running||readOnly||review?.rows===rows&&review.submitted)return;
  const sources=Object.fromEntries(accepted.map(j=>[j.code,j.item.sourceHash||'existing']));
  return execute('start',accepted.map(j=>j.code).join(' '),{
    library:review?.rows===rows?review.library:path,sources
  },bom||(review?.rows===rows&&review.keepDraft),()=>{
    if(review?.rows===rows)review.submitted=true;
    else forgetReview();
    $('bomDialog').close();
    $('queueList').hidden=false;
    if(!bom)delete $('chipFeedback').dataset.stale;
    else if(preview)$('chipFeedback').dataset.stale='1';
  });
}
function updateReviewResults(op,text){
  if(!review?.submitted)return;
  const requested=new Set(splitCodes(text));
  for(const row of review.rows){
    if(!requested.has(row.code)||row.skip||row.missing||(op==='start'&&!canSubmit(row)))continue;
    const job=batch.find(j=>j.code===row.code);
    if(job){row.state=job.state;row.message=job.message;row.kind=job.kind;row.diagram=job.diagram}
  }
}
function reviewDetail(row){
  review.selected=row;
  const detail=$('reviewDetail');
  detail.replaceChildren();detail.hidden=!row;
  if(!row)return;
  const info=element('div');
  const item=row.item;
  const pick=!row.code&&row.choices?.length;
  const title=pick?'本库候选 · '+row.choices.length+' 项':row.code||(row.skip?'不贴装':'请补全料号');
  info.append(element('strong',[title,item?.model].filter(Boolean).join('  ·  ')));
  const positions=row.refs?.split(', ')||[];
  if(positions.length>4){
    const list=element('details');
    list.append(element('summary','查看全部 '+positions.length+' 个位号'),element('div',row.refs,'mono'));
    info.append(list);
  }
  const note=pick?'按原表已识别的规格筛选，未自动选料。':row.missing?
    (row.code?'已从本库选定，未修改源文件和器件库。':'没有匹配的本库器件。请补充立创编号，或提供准确型号、阻容值和封装。'):
    row.message||(row.skip?'原表已标记不贴装':!item?'尚未读取模型':item.template?'已选模板 · '+item.template:
    review.bom&&!row.checks?'未提供可核对的规格，仅检查料号和模型':status[row.state]);
  info.append(element('p',note,problemRow(row)&&!row.missing&&row.state!=='paused'?'review-error':''));
  if(row.checks)info.append(element('p',row.checks));
  if(item?.modelHost)info.append(element('p','模型来源 · '+item.modelHost));
  if(row.needsRatings&&!review.submitted&&!records.has(row.code)){
    const acknowledge=action(row.manualRatings?'撤销人工复核':'我已按数据手册核对额定参数',()=>{
      row.manualRatings=!row.manualRatings;
      compareModel(row,item);paintReview();
    });
    acknowledge.disabled=running;
    acknowledge.setAttribute('aria-pressed',String(!!row.manualRatings));
    info.append(acknowledge);
    if(item?.pdf)info.append(action('数据手册',safe(()=>api('pdf',{code:row.code}))));
  }
  if(row.candidate&&!row.skip&&(!row.issue||(row.missing&&!row.code))&&!review.submitted){
    const toggle=action(row.useMark?'撤销标码解读':'按标码核对 '+row.candidate.label,()=>{
      row.useMark=!row.useMark;
      if(row.missing)row.choices=localChoices(row);
      if(row.item)compareModel(row,row.item);
      paintReview();
    },'btn-secondary btn-xs');
    toggle.setAttribute('aria-pressed',String(!!row.useMark));
    toggle.disabled=running;
    info.append(toggle);
  }
  chooseFromLibrary(info,row);
  if(row.diagram)info.append(diagramButton(row));
  if(!review.submitted&&canOfferTemplate(row))info.append(templateButton(row));
  if(item?.template&&row.state==='ready'&&!review.submitted){
    info.append(action('取消模板',()=>{
      Object.assign(row,{state:'blocked',kind:'NO_MODEL',item:null,message:'已取消模板，未获取在线模型'});
      catalog.delete(row.code);paintReview();
      if(preview&&batch===review.rows){renderQueue();renderTokens();inspect(undefined)}
    }));
  }
  if(item?.review)info.append(element('p','工艺复核 · '+item.review,'review-error'));
  if(item?.symbolReview)info.append(element('p','符号复核 · '+item.symbolReview,'review-error'));
  if(item?.fp&&!item.template){
    const same=[...records.values(),...review.rows.map(j=>j.item)].find(p=>p?.fp===item.fp&&p.code!==item.code);
    if(same)info.append(element('p','与 '+same.code+' 的 PCB 封装指纹相同，仅供核对。'));
  }
  detail.append(info);
  if(item){
    for(const pcb of [false,true]){
      const graphic=element('div','',pcb?'review-pad':'review-symbol');
      graphic.append(renderGeometry(item,pcb)||element('small','无本地焊盘图'));
      detail.append(graphic);
    }
    wireDiagrams(detail,pinPairs(item),pin=>highlightPin(detail,pin));
  }
}
function referenceCell(row,query){
  const refs=row.refs?.split(', ')||[];
  const cell=element('td',row.refs||'—');
  const match=query&&refs.includes(query);
  if(refs.length<=4&&!match)return cell;
  cell.replaceChildren();
  const show=match?[query,...refs.filter(v=>v!==query)]:refs;
  show.slice(0,4).forEach((ref,i)=>{
    if(i)cell.append(', ');
    cell.append(ref===query?element('mark',ref):ref);
  });
  if(refs.length>4)cell.append(element('small','共 '+refs.length+' 个位号'));
  return cell;
}
function paintReview(){
  const {rows,bom,submitted,onlyIssues}=review;
  const pending=rows.filter(j=>j.state==='unchecked').length;
  const resumable=pending+rows.filter(j=>j.retryable&&j.state!=='unchecked').length;
  const active=rows.find(j=>j.state==='checking');
  const lookup=bom&&!review.checked&&pending>0;
  const n=rows.filter(j=>j.state==='ready'||(!bom&&j.state==='existing')).length;
  const templates=rows.filter(j=>j.state==='ready'&&j.item?.template).length;
  const choices=rows.filter(j=>j.choices?.length);
  if(!choices.length)review.onlyChoices=false;
  $('reviewMatches').hidden=!choices.length;
  $('reviewMatches').textContent='本库候选 · '+choices.length+' 行';
  $('reviewMatches').setAttribute('aria-pressed',String(review.onlyChoices));
  $('reviewFilter').setAttribute('aria-pressed',String(onlyIssues));
  $('reviewGo').textContent=running?'预检中…':lookup?'预检 '+pending+' 个新料号':submitted?'已提交':
    templates?(n===templates?'导入所选模板':'导入已核对项')+' · '+n:n?'只导入通过项 · '+n:'无可导入项';
  $('reviewGo').disabled=running||readOnly||submitted||(!lookup&&!n);
  $('reviewPause').hidden=!running;
  $('reviewResume').hidden=running||submitted||!review.checked||!resumable;
  const ratingsOnly=!pending&&rows.filter(j=>j.retryable).every(j=>j.needsRatings);
  $('reviewResume').textContent=(ratingsOnly?'重查商城参数':'继续预检')+' · '+resumable;
  $('reviewPause').disabled=stopChecks;
  $('reviewClose').disabled=$('reviewExport').disabled=$('reviewReport').disabled=running;
  const progress=$('reviewProgress');
  progress.hidden=!running;
  progress.max=rows.length;progress.value=rows.length-pending-Number(!!active);
  $('reviewInfo').textContent=active?'正在读取 '+active.code+' · 未写库':
    lookup?'预检仅查询新料号。指定额定参数时也查商城，原表留在本机。':
    submitted?'核对单已提交。可在主窗口继续暂停项或重试失败项。':
    templates?'含 '+templates+' 颗手动选用模板的器件。会保留来源，未做实机放件验证。':
    (bom?'只新增预检通过的料号，库内已有项不写入。':'只提交通过项和库内已有项。')+'预检不代表实机放置通过。';
  const scope=review.onlyChoices?choices:onlyIssues?rows.filter(problemRow):rows;
  const query=review.search.trim().normalize('NFKC').toUpperCase();
  const exact=row=>row.code===query||row.refs?.split(', ').includes(query);
  const precise=query&&rows.some(exact);
  const visible=!query?scope:scope.filter(row=>{
    if(precise)return exact(row);
    const fields=[row.code,row.mpn,row.item?.model,row.value,row.package];
    if(fields.some(v=>v&&String(v).toUpperCase().includes(query)))return true;
    const refs=row.refs?.split(', ')||[];
    return /\d$/.test(query)?refs.includes(query):refs.some(v=>v.startsWith(query));
  });
  review.visible=new Set(visible);
  $('reviewSummary').textContent=(visible.length===rows.length?'':'显示 '+visible.length+' / '+rows.length+' · ')+counters(rows);
  if(!running&&visible.length!==rows.length)$('reviewInfo').textContent='已筛选 · 预检、导入与导出仍按整张核对单处理。';
  const selected=visible.includes(review.selected)?review.selected:visible.find(problemRow)||visible[0];
  $('reviewEmpty').hidden=!!visible.length;
  $('reviewEmpty').textContent=query?'当前筛选中没有匹配项，请清空搜索或取消筛选。':'当前没有问题项。';
  const body=$('reviewRows');
  body.replaceChildren(...visible.map(row=>{
    const tr=element('tr');
    tr.setAttribute('aria-selected',String(row===selected));
    const code=element('td');
    const select=()=>{
      body.querySelector('[aria-selected=true]')?.setAttribute('aria-selected','false');
      tr.setAttribute('aria-selected','true');
      reviewDetail(row);
    };
    const button=action(row.code||(row.missing?'待补全':row.skip?'—':'缺失 / 无效'),select,'btn-ghost btn-xs mono');
    tr.onclick=e=>{if(!e.target.closest('button'))select()};
    code.append(button);
    if(row.lines)code.append(element('small','行 '+row.lines.join(', ')));
    const expected=element('td',row.mpn||'—');
    const actual=element('td',row.item?.model||'—');
    for(const [cell,data] of [[expected,row],[actual,row.item]]){
      const sub=[data?.value!==data?.model&&data?.value,data?.package].filter(Boolean).join(' · ');
      if(sub)cell.append(element('small',sub));
    }
    if(markingNote(row))expected.append(element('small',markingNote(row)));
    const ratings=[row.voltage,row.tolerance&&'±'+row.tolerance].filter(Boolean);
    if(ratings.length&&!row.value.includes(','))expected.append(element('small',ratings.join(' · ')));
    const found=[row.item?.voltage,row.item?.tolerance&&'±'+row.item.tolerance].filter(Boolean);
    if(ratings.length&&found.length)actual.append(element('small',found.join(' · ')));
    const result=element('td');
    result.append(reviewBadge(row));
    if(row.choices?.length&&!row.code)result.append(element('small','本库候选 '+row.choices.length+' 项','has-choice'));
    else if(problemRow(row)&&row.message)result.append(element('small',row.missing?'本库无匹配':row.message,row.missing||row.state==='paused'?'':'review-error'));
    tr.append(code,referenceCell(row,query),expected,actual,result);
    return tr;
  }));
  reviewDetail(selected);
}
function exportReview(){
  // Treat every field, including third-party model names, as spreadsheet text.
  function field(value){
    let s=String(value??'').replace(/[\x00-\x1f]/g,' ');
    if(/^[\s\p{Cf}\p{Cc}]*[=+\-@]/u.test(s.normalize('NFKC')))s="'"+s;
    return '"'+s.replaceAll('"','""')+'"';
  }
  const rows=[['行号','位号','立创编号','BOM 型号','BOM 器件值','BOM 封装','实际型号','实际器件值','实际封装','状态','原因','规格核对','工艺复核','符号复核','PCB 封装','模板来源','标码解读','BOM 额定电压','BOM 精度','实际额定电压','实际精度','补号来源']];
  for(const j of review.rows)rows.push([j.lines?.join(', '),j.refs,j.code,j.mpn,j.value,j.package,j.item?.model,
    j.item?.value,j.item?.package,reviewStatus(j),j.message,j.checks,j.item?.review,j.item?.symbolReview,j.item?.fp,j.item?.template,markingNote(j),
    j.voltage,j.tolerance,j.item?.voltage,j.item?.tolerance,j.missing&&j.code?'原表缺号 · 本库手动选定':'']);
  if(review.sheet)rows.forEach((row,i)=>row.push(i?review.sheet:'工作表'));
  const csv=rows.map(r=>r.map(field).join(',')).join('\r\n');
  const link=element('a');
  link.href=URL.createObjectURL(new Blob(['\ufeff',csv],{type:'text/csv;charset=utf-8'}));
  link.download='JTC-核对单.csv';link.click();
  setTimeout(()=>URL.revokeObjectURL(link.href),2000);
}
