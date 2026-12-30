'use strict';

// Keep the search separate from the import draft and the BOM's explicit choices.
function openMarking(){
  if(running)return;
  const box=element('div','','marking-tool');
  const bar=element('div','','marking-entry');
  const field=element('input');
  field.type='text';field.maxLength=40;field.autocomplete='off';field.spellcheck=false;
  field.setAttribute('aria-label','输入丝印或带单位的标称值');
  field.placeholder='丝印或标称值';
  field.value=$('searchInput').value.trim().slice(0,40)||'104';
  const result=element('div','','marking-result');
  result.setAttribute('role','status');
  const matches=element('div','','marking-matches');
  const note=element('small','E24、E96 表示标称值系列。同值器件仅供查找，请核对封装、公差和额定值。');
  let timer,revision=0;

  function show(part){
    $('modal').close();
    changeTab('all');
    inspect(part,true);
    const row=$('partsBody').querySelector('[aria-selected="true"]');
    row?.scrollIntoView({block:'nearest'});
    if(!compact.matches)row?.focus({preventScroll:true});
  }

  function paint(items){
    result.replaceChildren();matches.replaceChildren();
    if(!items.length){
      result.textContent=/^\d{3}K$/.test(field.value.trim())?'末尾 K 可能表示电容的公差。查阻值请写 kΩ，查电容码请只输入前三位。':
        '没有可确认的读法。可试 104、01D，或补全单位，如 104 Ω。';
      return;
    }
    const local=[];
    for(const item of items){
      const group=item.nominal.startsWith('R:')?'电阻':'电容';
      const section=element('section');
      const title=element('strong',group);
      title.prepend(partIcon(group));
      const rule=element('span','','marking-rule');
      const [prefix,power,unit]=item.rule.split(/\^(-?\d+)/);
      rule.append(prefix);
      if(power)rule.append(element('sup',power),unit);
      section.append(title,element('b',item.value,'mono'),rule);
      if(item.codes.length)section.append(element('span','常见丝印　'+item.codes.join('  '),'marking-codes mono'));
      if(item.series.length)section.append(element('span','所属系列　'+item.series.join(' / ')));
      result.append(section);
      for(const part of records.values()){
        if(part.group===group&&part.nominal&&part.nominal===item.nominal&&!part.specConflict&&!part.assetIssue){
          const button=action('',()=>show(part),'marking-part');
          const desc=element('span',part.model,'marking-model');
          const specs=part.specs||{};
          const ratings=[part.maker,part.voltage,specs.Tolerance||part.tolerance,
            group==='电容'?specs['Temperature Coefficient']:specs['Power(Watts)']].filter(Boolean);
          if(ratings.length)desc.append(element('small',ratings.join('　')));
          button.append(partIcon(group),element('b',part.code,'mono'),desc,
            element('strong',item.value),element('span',part.package));
          button.title='查看 '+part.code+' · '+part.model;
          local.push(button);
        }
      }
    }
    matches.append(element('strong',local.length?'本库同值器件　'+local.length:'本库暂无可确认的同值器件'),...local);
  }

  async function query(){
    clearTimeout(timer);
    const current=++revision;
    const text=field.value.trim();
    if(!text){
      matches.replaceChildren();idle();
      result.textContent='输入三位码、四位电阻码、EIA-96 短码或带单位的数值。';return
    }
    pending();
    try{
      const data=await api('marking',{text});
      if(current===revision&&box.isConnected)paint(data);
    }catch(e){
      if(current===revision){result.textContent=e.message;matches.replaceChildren()}
    }finally{if(current===revision)idle()}
  }
  function pending(){matches.inert=true;box.setAttribute('aria-busy','true')}
  function idle(){matches.inert=false;box.setAttribute('aria-busy','false')}
  field.oninput=()=>{
    ++revision;clearTimeout(timer);pending();
    timer=setTimeout(query,110);
  };
  field.onkeydown=e=>{if(e.key==='Enter'&&!e.isComposing){e.preventDefault();query()}};
  bar.append(field);
  for(const sample of ['104','1003','01D','4K7','0.1 µF']){
    bar.append(action(sample,()=>{field.value=sample;field.select();query()},'btn-secondary btn-xs mono'));
  }
  box.append(bar,result,matches,note);
  dialog('丝印查值',[box],'关闭');
  $('modal').addEventListener('close',()=>{clearTimeout(timer);++revision},{once:true});
  field.focus();field.select();query();
}
