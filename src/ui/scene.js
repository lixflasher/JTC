'use strict';
// The portable build only needs CSS colors. No online graphics or media downloads.
(async()=>{
  const {dataset}=document.documentElement;
  const prefs=await window.appearance.ready;
  const themes=['star','flower','lime'];
  function apply(theme,glass){
    dataset.theme=themes.includes(theme)?theme:'flower';
    dataset.glass=glass==='off'?'off':'on';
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
  $('btnSettings').title='关于 JTC 与本地数据';
  $('btnSettings').setAttribute('aria-label',$('btnSettings').title);
  $('btnSettings').onclick=()=>dialog('JTC · Windows 预览版',[
    element('p','当前目标库'),
    element('pre',$('targetPathText').title),
    element('p','预览会查询在线模型。点击导入后才会写入器件库。'),
    element('p','最近 100 条失败记录保存在本机。首次使用个人 CIS 请阅读使用教程。')
  ],'关闭');
  apply(prefs.theme,prefs.glass);
})();
