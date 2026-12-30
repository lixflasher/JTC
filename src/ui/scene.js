'use strict';
// The portable build uses solid CSS surfaces with no online graphics or media downloads.
(async()=>{
  const root=document.documentElement,{dataset}=root;
  const prefs=await window.appearance.ready;
  const themes=['star','flower','lime'];
  const hudKey='jlc166.hud.v1';
  let hudOn=true;
  try{if(localStorage.getItem(hudKey)==='off')hudOn=false}catch{}
  function apply(theme,glass){
    dataset.theme=themes.includes(theme)?theme:'flower';
    dataset.glass=glass==='off'?'off':'on';
    dataset.hud=hudOn?'on':'off';
    const hudToggle=$('toggleHud');
    if(hudToggle){
      hudToggle.setAttribute('aria-pressed',String(hudOn));
      hudToggle.textContent=hudOn?'视窗 · 开':'视窗 · 关';
    }
    $('themeSeg').style.setProperty('--slot',themes.indexOf(dataset.theme));
    setPressed('themeSeg','scene',dataset.theme);
    $('glass').setAttribute('aria-pressed',String(dataset.glass==='on'));
  }
  function change(theme,glass){
    apply(theme,glass);
    window.appearance.save({theme:dataset.theme,glass:dataset.glass}).catch(()=>{});
  }
  for(const b of all('[data-scene]'))b.onclick=()=>change(b.dataset.scene,dataset.glass);
  $('glass').onclick=()=>change(dataset.theme,dataset.glass==='on'?'off':'on');
  const hudBtn=$('toggleHud');
  if(hudBtn)hudBtn.onclick=()=>{
    hudOn=!hudOn;
    try{localStorage.setItem(hudKey,hudOn?'on':'off')}catch{}
    apply(dataset.theme,dataset.glass);
  };
  $('btnSettings').title='关于 JTC 与本地数据';
  $('btnSettings').setAttribute('aria-label',$('btnSettings').title);
  $('btnSettings').onclick=()=>dialog('JTC · Windows 预览版',[
    element('p','当前目标库'),
    element('pre',$('targetPathText').title),
    element('p','预览会查询在线模型。点击导入后才会写入器件库。'),
    element('p','最近 100 条失败记录保存在本机。首次使用个人 CIS 请阅读使用教程。')
  ],'关闭');

  function mountSegMask(id){
    const seg=$(id);if(!seg||seg.querySelector('.seg-mask'))return;
    const mask=document.createElement('span');
    mask.className='seg-mask';mask.setAttribute('aria-hidden','true');
    seg.classList.add('seg-has-mask');seg.prepend(mask);
    const update=()=>{
      const active=seg.querySelector('button[aria-pressed="true"]');
      if(!active||!active.offsetWidth){mask.style.opacity='0';return}
      mask.style.opacity='1';
      seg.style.setProperty('--seg-x',active.offsetLeft+'px');
      seg.style.setProperty('--seg-w',active.offsetWidth+'px');
    };
    new MutationObserver(update).observe(seg,{subtree:true,attributes:true,attributeFilter:['aria-pressed']});
    new ResizeObserver(update).observe(seg);
    requestAnimationFrame(update);
  }
  mountSegMask('cadSeg');
  mountSegMask('statusSeg');

  document.addEventListener('click',e=>{
    if(dataset.theme!=='star')return;
    const btn=e.target.closest('.btn-primary,.btn-secondary,.hud-btn,.hud-clip');
    if(!btn||btn.disabled)return;
    btn.removeAttribute('data-confirm');
    void btn.offsetWidth;
    btn.setAttribute('data-confirm','1');
    setTimeout(()=>btn.removeAttribute('data-confirm'),120);
    window.jtcMotion?.keycapPress(btn);
    if(btn.matches('[data-view]'))requestAnimationFrame(()=>window.jtcMotion?.staggerRows($('partsBody')));
  },true);

  for(const dlgId of ['modal','bomDialog','modelDialog']){
    const dlg=$(dlgId);if(!dlg)continue;
    new MutationObserver(()=>{if(dlg.open)window.jtcMotion?.dialogOpen(dlg)}).observe(dlg,{attributes:true,attributeFilter:['open']});
  }

  const eia96=[100,102,105,107,110,113,115,118,121,124,127,130,133,137,140,143,147,150,154,158,162,165,169,174,
    178,182,187,191,196,200,205,210,215,221,226,232,237,243,249,255,261,267,274,280,287,294,301,309,
    316,324,332,340,348,357,365,374,383,392,402,412,422,432,442,453,464,475,487,499,511,523,536,549,
    562,576,590,604,619,634,649,665,681,698,715,732,750,768,787,806,825,845,866,887,909,931,953,976];
  const eiaMult={Z:.001,Y:.01,R:.01,S:.1,X:.1,A:1,B:10,C:100,D:1000,E:10000,F:100000};
  const fmtUnit=(val,units)=>{
    let v=val,i=0;
    while(v>=1000&&i<units.length-1){v/=1000;i++}
    return (Number.isInteger(v)?v:Number(v.toPrecision(3)))+units[i];
  };
  function decodeQuickMarking(raw){
    const s=(raw||'').trim().toUpperCase();
    if(!s)return null;
    if(/^\d{3}$/.test(s)){
      const m=Number(s[0]+s[1]),e=Number(s[2]);
      const r=m*Math.pow(10,e),c=m*Math.pow(10,e);
      return{kind:'marking',code:s,r:fmtUnit(r,['Ω','kΩ','MΩ','GΩ']),c:fmtUnit(c,['pF','nF','µF','mF']),
        text:'R:'+fmtUnit(r,['Ω','kΩ','MΩ','GΩ'])+' | C:'+fmtUnit(c,['pF','nF','µF','mF'])};
    }
    if(/^\d{4}$/.test(s)){
      const r=Number(s.slice(0,3))*Math.pow(10,Number(s[3]));
      return{kind:'marking',code:s,r:fmtUnit(r,['Ω','kΩ','MΩ','GΩ']),text:'R:'+fmtUnit(r,['Ω','kΩ','MΩ','GΩ'])};
    }
    const rkm=/^(\d+)([RKM])(\d+)$/.exec(s);
    if(rkm){
      const mult={R:1,K:1000,M:1000000}[rkm[2]];
      const r=Number(rkm[1]+'.'+rkm[3])*mult;
      return{kind:'marking',code:s,r:fmtUnit(r,['Ω','kΩ','MΩ','GΩ']),text:'R:'+fmtUnit(r,['Ω','kΩ','MΩ','GΩ'])};
    }
    const eia=/^(0[1-9]|[1-8]\d|9[0-6])([ZYRSXABCDEF])$/.exec(s);
    if(eia){
      const r=eia96[Number(eia[1])-1]*eiaMult[eia[2]];
      return{kind:'marking',code:s,r:fmtUnit(r,['Ω','kΩ','MΩ','GΩ']),text:'R:'+fmtUnit(r,['Ω','kΩ','MΩ','GΩ'])+' (E96)'};
    }
    return null;
  }
  let alertHandler=null,receiptAction=null,lastCount=null,lastReceiptKey='';
  const alertBtn=$('hudAlert'),runActBtn=$('hudRunAct');
  if(alertBtn)alertBtn.onclick=()=>{if(alertHandler)alertHandler()};
  if(runActBtn)runActBtn.onclick=()=>{
    if(receiptAction){const fn=receiptAction;fn();return}
    $('hudRunBar').hidden=true;$('hudCmdBar').hidden=false;
    $('hudCmdInput')?.focus({preventScroll:true});
  };
  window.jtcHud={
    decodeQuickMarking,
    wipeCad(toSch){
      const canvas=$('cadCanvas');if(!canvas)return;
      if(window.jtcMotion){window.jtcMotion.wipeCad(canvas,toSch);return}
      canvas.classList.remove('wipe-ltr','wipe-rtl');
      void canvas.offsetWidth;
      canvas.classList.add(toSch?'wipe-ltr':'wipe-rtl');
    },
    setTelemetry({count=0,env='就绪',alertText='',onAlert=null}={}){
      const c=$('hudCount'),e=$('hudEnv'),a=$('hudAlert');
      if(c){
        c.textContent='库内 '+count;
        if(lastCount!==null&&count>lastCount){
          c.classList.remove('count-bump');void c.offsetWidth;c.classList.add('count-bump');
        }
        lastCount=count;
      }
      if(e)e.textContent=env;
      alertHandler=onAlert||null;
      if(a){a.hidden=!alertText;if(alertText)a.textContent=alertText}
      if(alertText)window.jtcMotion?.setState('glitch');
    },
    setRun({active=false,done=0,total=0,code='',stage=''}={}){
      const bar=$('hudRunBar'),txt=$('hudRunText'),cmd=$('hudCmdBar'),act=$('hudRunAct');
      if(!bar||!cmd||!txt)return;
      if(!active){
        if(!bar.dataset.kind){bar.hidden=true;cmd.hidden=false;window.jtcMotion?.setState('idle')}
        return;
      }
      lastReceiptKey='';receiptAction=null;
      delete bar.dataset.kind;
      if(act)act.hidden=true;
      const n=Math.max(1,total),filled=Math.round(Math.min(1,done/n)*10);
      const meter='█'.repeat(filled)+'░'.repeat(10-filled);
      txt.textContent='> 同步中'+(code?' '+code:'')+' ['+done+'/'+n+'] '+meter+(stage?' · '+stage:'');
      bar.hidden=false;cmd.hidden=true;
      window.jtcMotion?.setState('syncing');
    },
    showReceipt(kind,text,onAction){
      const bar=$('hudRunBar'),txt=$('hudRunText'),cmd=$('hudCmdBar'),act=$('hudRunAct');
      if(!bar||!cmd||!txt)return;
      if(!text){
        delete bar.dataset.kind;lastReceiptKey='';receiptAction=null;
        bar.hidden=true;cmd.hidden=false;
        window.jtcMotion?.setState('idle');return;
      }
      const key=kind+':'+text;
      receiptAction=typeof onAction==='function'?onAction:null;
      if(act){
        act.hidden=false;
        act.textContent=receiptAction?'定位异常':'继续输入';
      }
      bar.hidden=false;cmd.hidden=true;
      if(key!==lastReceiptKey){
        lastReceiptKey=key;
        delete bar.dataset.kind;
        void bar.offsetWidth;
        bar.dataset.kind=kind;
        if(window.jtcMotion){window.jtcMotion.receiptSweep(bar,txt,text,kind)}
        else{txt.textContent=text}
      }else{
        txt.textContent=text;
        bar.dataset.kind=kind;
      }
    },
    showStamp(kind,text){this.showReceipt(kind,text,null)},
    bindCommand(handlers){
      const field=$('hudCmdInput'),out=$('hudReadout'),clip=$('hudClipBtn');
      if(!field||!out)return;
      function showOut(msg,tone=''){
        out.hidden=!msg;out.textContent=msg;
        if(tone)out.dataset.tone=tone;else delete out.dataset.tone;
      }
      function inspectText(){
        const raw=field.value.trim();
        if(!raw){showOut('');return}
        const upper=raw.toUpperCase();
        if(/^C[1-9]\d{0,11}$/.test(upper)){
          const hit=handlers.findPart?.(upper);
          showOut(hit?'库内已有 · 回车定位':'未入库 · 回车导入',hit?'ok':'');
          return;
        }
        if(/^https?:\/\//i.test(raw)){
          showOut('立创链接 · 回车识别','');return;
        }
        const dec=decodeQuickMarking(raw);
        if(dec){
          const n=handlers.countMatches?.(dec)||0;
          showOut(dec.text+(n?' · 库'+n:''),'');
          return;
        }
        showOut('回车搜索或填入导入','');
      }
      field.oninput=inspectText;
      field.onkeydown=e=>{
        if(e.isComposing)return;
        if(e.key==='Escape'){field.value='';showOut('');field.blur();return}
        if(e.key!=='Enter')return;
        e.preventDefault();
        const raw=field.value.trim();if(!raw)return;
        const upper=raw.toUpperCase();
        if(/^C[1-9]\d{0,11}$/.test(upper)){
          const hit=handlers.findPart?.(upper);
          if(hit){handlers.onSelectPart?.(hit);field.value='';showOut('');return}
          handlers.onEnqueue?.(upper);field.value='';showOut('');return;
        }
        if(/^https?:\/\//i.test(raw)||/[\s,，;；、]/.test(raw)){
          handlers.onEnqueue?.(raw);field.value='';showOut('');return;
        }
        const dec=decodeQuickMarking(raw);
        if(dec&&handlers.onOpenMarking){
          handlers.onOpenMarking(raw);field.value='';showOut('');return;
        }
        handlers.onSearch?.(raw);
      };
      if(clip)clip.onclick=async()=>{
        if(!navigator.clipboard?.readText){
          showOut('当前环境不支持读取剪贴板，请直接粘贴','err');
          field.focus();return;
        }
        try{
          const text=(await navigator.clipboard.readText()).trim();
          if(!text){showOut('剪贴板为空','err');return}
          field.value=text.replace(/\s+/g,' ').slice(0,80);
          inspectText();
          if(/^https?:\/\//i.test(text)||/^C[1-9]\d{0,11}$/i.test(text)||/[\s,，;；、]/.test(text)){
            handlers.onEnqueue?.(text);
          }else{field.focus()}
        }catch{showOut('请先允许剪贴板读取或手动 Ctrl+V','err');field.focus()}
      };
    },
  };
  apply(prefs.theme,prefs.glass);
  document.dispatchEvent(new Event('jtc-hud-ready'));
})();
