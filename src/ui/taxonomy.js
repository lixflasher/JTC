'use strict';
// Local browsing taxonomy only. Never manufacture a supplier code for an illustration.
const groups={
  resistor:'电阻',capacitor:'电容',inductor:'电感',ic:'集成电路',diode:'二极管',
  transistor:'晶体管',thyristor:'晶闸管',conn:'连接器',crystal:'晶体与振荡器',power:'电源管理',
  led:'发光器件',memory:'存储器',sensor:'传感器',module:'通信模块',
  switch:'开关',relay:'继电器',fuse:'电路保护',other:'未分类'
};
const partKey=Object.fromEntries(Object.entries(groups).map(([id,label])=>[label,id]));
const categoryPaths={
  thyristor:'M12 2v5m0 10v5M5 7h14M5 17h14M5 7l4 9 4-9M11 17l4-9 4 9M8 17l-3 4H2',
  inductor:'M1 12h2a3 3 0 0 1 6 0a3 3 0 0 1 6 0a3 3 0 0 1 6 0h2',
  diode:'M1 12h6m10 0h6M7 6l10 6-10 6zM17 6v12',
  transistor:'M2 12h7m0-7v14m0-9 9-6V2M9 14l9 6v2m-4-2h4l-1-4',
  crystal:'M1 12h5m12 0h5M6 6v12m12-12v12M9 5h6v14H9z',
  power:'M14 2 4 14h7l-1 8 10-12h-7z',
  led:'M1 15h6m9 0h7M7 10l9 5-9 5zM16 10v10m-6-13 4-4h-3m3 0v3m3 2 4-4h-3m3 0v3',
  memory:'M3 5h18v13H3zM7 8v4m5-4v4m5-4v4M7 16v4m5-4v4m5-4v4',
  sensor:'M5 5Q-1 12 5 19m3-11q-3 4 0 8M19 5q6 7 0 14m-3-11q3 4 0 8M12 10a2 2 0 1 0 .01 4A2 2 0 0 0 12 10',
  module:'M3 7q9-8 18 0M6 10q6-5 12 0M9 13q3-2 6 0M12 16v5m-3 0h6',
  switch:'M1 15h4m14 0h4M7 13a2 2 0 1 0 .01 4A2 2 0 0 0 7 13m10 0a2 2 0 1 0 .01 4A2 2 0 0 0 17 13M8 13l9-8',
  relay:'M1 17h4m14 0h4M5 14h14v6H5zM1 8h5l11-5m1 5h5M12 10v2',
  fuse:'M1 12h22M5 8h14v8H5z',
  other:'M3 5h6l2 2h10v13H3zM12 10v4m0 3v.2'
};
function partIcon(group){
  const paths={
    ...categoryPaths,
    resistor:'M1 12h4m14 0h4M5 8.5h14v7H5z',
    capacitor:'M1 12h9m4 0h9M10 5v14m4-14v14',
    ic:'M5 5h14v14H5zM9 9h6v6H9zM8 2v3m4-3v3m4-3v3M8 19v3m4-3v3m4-3v3M2 8h3m-3 4h3m-3 4h3M19 8h3m-3 4h3m-3 4h3',
    conn:'M3 6h18v11H3zM7 10v3m5-3v3m5-3v3M7 17v3m5-3v3m5-3v3'
  };
  const key=partKey[group]||group;
  const part=document.createElement('span');
  part.className='component-icon '+(paths[key]?key:'unknown');
  part.innerHTML=paths[key]?'<svg viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-linecap="round" stroke-linejoin="round"><path d="'+paths[key]+'"/></svg>':icon('package');
  return part;
}
