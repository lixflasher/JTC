'use strict';
// Offline GSAP 3.15.1 + Rive 2.61.0 motion engine for JTC.
// Zero network fetches, zero external WASM paths, respects prefers-reduced-motion.
(()=>{
  const root=document.documentElement;
  const reduced=matchMedia('(prefers-reduced-motion: reduce)');
  const hasGsap=typeof window.gsap==='object'&&typeof window.gsap.timeline==='function';
  if(hasGsap){
    if(window.ScrambleTextPlugin)window.gsap.registerPlugin(window.ScrambleTextPlugin);
    root.dataset.gsap='on';
  }
  const canAnimate=()=>hasGsap&&!reduced.matches&&root.dataset.theme==='star';

  // Embedded 64x64 four-state Rive status beacon (idle | syncing | ok | glitch).
  const RIV_B64="UklWRQcAAKABAAAAAAAXAAEECUp0Y0JlYWNvbgcAAIBCCAAAgEIAAwQDUGlwBQANAABIQg4AAGBBAAcFARQAACBBFQAAIEEfAAAAQKEBAAAAQKIBAAAAQKMBAAAAQAAUBQEAEgUDJYo+//8AAwQFUHVsc2UFAA0AAABCDgAAAEIABAUFFAAAUEEVAABQQQAUBQUAEgUHJbL/fP8AAwQGQ3V0b3V0BQANAAAAQg4AAABCAAcFCRQAAKBBFQAAoEEfAAAAQKEBAAAAQKIBAAAAQKMBAAAAQAAUBQkAEgULJRoLCf8AAwQDTWlkBQANAAAAQg4AAABCAAcFDRQAAAhCFQAACEIfAABAQKEBAABAQKIBAABAQKMBAABAQAAUBQ0AEgUPJeD1OP8AAwQEUmluZwUADQAAAEIOAAAAQgAHBREUAAA4QhUAADhCHwAAgEChAQAAgECiAQAAgECjAQAAgEAAFAURABIFEyVjSxr/AB83BGlkbGU4PDl4OgAAgD87AQAZMxEAGjUPAB5DAEYAAAAARAEAHkN4RtsPyT9EAQAZMw0AGjUPAB5DAEbbD0k/RAEAHkN4RuTLFkBEAQAZMwUAGjUQAB5DAEbsUTg/RAEAHkM8RuF6lD9EAQAeQ3hG7FE4P0QBABo1EQAeQwBG7FE4P0QBAB5DPEbhepQ/RAEAHkN4RuxROD9EAQAfNwdzeW5jaW5nODw5MDoAAIA/OwEAGTMRABo1DwAeQwBGAAAAAEQBAB5DMEbbD8lARAEAGTMNABo1DwAeQwBG2w/JQEQBAB5DMEYAAAAARAEAGTMFABo1EAAeQwBGAAAAP0QBAB5DGEaambk/RAEAHkMwRgAAAD9EAQAaNREAHkMARgAAAD9EAQAeQxhGmpm5P0QBAB5DMEYAAAA/RAEAGTMBABo1EAAeQwBGMzMzP0QBAB5DGEYzM7M/RAEAHkMwRjMzMz9EAQAaNREAHkMARjMzMz9EAQAeQxhGMzOzP0QBAB5DMEYzMzM/RAEAHzcCb2s4PDkkOgAAgD87AAAZMxEAGjUPAB5DAEYAAAAARAEAHkMQRtsPST9EAQAeQyRG2w9JP0QBABkzDQAaNRAAHkMARmZmJj9EAQAeQw5G9iicP0QBAB5DJEYAAIA/RAEAGjURAB5DAEZmZiY/RAEAHkMORvYonD9EAQAeQyRGAACAP0QBABkzBQAaNRAAHkMARpqZmT5EAQAeQw5GzczMP0QBAB5DJEYAAKA/RAEAGjURAB5DAEaamZk+RAEAHkMORs3MzD9EAQAeQyRGAACgP0QBAB83BmdsaXRjaDg8OTA6AACAPzsBABkzEQAaNQ0AHkMARgAAAEJEAAAeQwZGAADQQUQAAB5DDEYAABhCRAAAHkMSRgAA6EFEAAAeQxhGAAAAQkQAAB5DMEYAAABCRAAAGTMNABo1DQAeQwBGAAAAQkQAAB5DCEYAABRCRAAAHkMQRgAA2EFEAAAeQxhGAAAAQkQAAB5DMEYAAABCRAAAGTMBABo1EAAeQwBGzczMP0QAAB5DDEbNzEw/RAAAHkMYRgAAwD9EAAAeQzBGAACAP0QAABo1EQAeQwBGzczMP0QAAB5DDEbNzEw/RAAAHkMYRgAAwD9EAAAeQzBGAACAP0QAAA==";
  let beacon=null,beaconReady=false,desiredState='idle',currentState='';
  function applyRiveState(){
    if(!beacon||!beaconReady)return;
    const active=!reduced.matches&&!document.hidden;
    if(!active){beacon.pause();return}
    if(desiredState!==currentState){
      try{beacon.stop();beacon.play(desiredState);currentState=desiredState}catch{}
    }else{
      try{beacon.play(desiredState)}catch{}
    }
  }
  function mountBeacon(){
    const canvas=document.getElementById('hudRiveBeacon');
    if(!canvas||!window.rive?.Rive||beacon)return;
    try{
      if(window.rive.Rive)window.rive.Rive.suppressDeprecationWarnings=['animations-param'];
      const raw=atob(RIV_B64);
      const bytes=new Uint8Array(raw.length);
      for(let i=0;i<raw.length;i++)bytes[i]=raw.charCodeAt(i);
      beacon=new window.rive.Rive({
        buffer:bytes.buffer,
        canvas,
        autoplay:!reduced.matches,
        animations:'idle',
        layout:window.rive.Layout?new window.rive.Layout({fit:window.rive.Fit.Contain,alignment:window.rive.Alignment.Center}):undefined,
        onLoad:()=>{
          beaconReady=true;currentState='idle';
          beacon.resizeDrawingSurfaceToCanvas?.();
          applyRiveState();
        },
      });
    }catch{}
  }
  mountBeacon();
  document.addEventListener('visibilitychange',applyRiveState);
  reduced.addEventListener('change',applyRiveState);

  const SCRAMBLE_CHARS='01#/_><[]';
  function scramble(el,text,opts={}){
    if(!el)return;
    const value=String(text??'');
    if(!canAnimate()||!window.ScrambleTextPlugin||value.length>48){
      el.textContent=value;return;
    }
    window.gsap.killTweensOf(el);
    window.gsap.to(el,{
      duration:opts.duration??0.28,
      scrambleText:{text:value,chars:opts.chars||SCRAMBLE_CHARS,speed:opts.speed??0.6,revealDelay:0},
      ease:'none',
    });
  }

  function wipeCad(canvasEl,toSch){
    if(!canvasEl)return;
    const svg=canvasEl.querySelector('svg');
    if(!svg)return;
    if(!hasGsap||reduced.matches){
      canvasEl.classList.remove('wipe-ltr','wipe-rtl');
      void canvasEl.offsetWidth;
      canvasEl.classList.add(toSch?'wipe-ltr':'wipe-rtl');
      return;
    }
    window.gsap.killTweensOf(svg);
    let blade=canvasEl.querySelector('.cad-blade');
    if(!blade){
      blade=document.createElement('span');
      blade.className='cad-blade';blade.setAttribute('aria-hidden','true');
      canvasEl.append(blade);
    }
    window.gsap.killTweensOf(blade);
    const tl=window.gsap.timeline();
    tl.fromTo(svg,
      {clipPath:toSch?'inset(0 100% 0 0)':'inset(0 0 0 100%)',scale:0.985,transformOrigin:'50% 50%'},
      {clipPath:'inset(0 0% 0 0%)',scale:1,duration:0.28,ease:'power3.out',clearProps:'clipPath,transform'},
      0
    ).fromTo(blade,
      {left:toSch?'0%':'100%',opacity:1},
      {left:toSch?'100%':'0%',opacity:0,duration:0.28,ease:'power3.out'},
      0
    );
  }

  function glitch(el){
    if(!el||!canAnimate())return;
    window.gsap.killTweensOf(el);
    window.gsap.timeline()
      .to(el,{x:-3,skewX:-5,duration:0.05,ease:'steps(1)'})
      .to(el,{x:3,skewX:4,duration:0.05,ease:'steps(1)'})
      .to(el,{x:-1.5,skewX:-2,duration:0.05,ease:'steps(1)'})
      .to(el,{x:0,skewX:0,duration:0.08,ease:'power2.out',clearProps:'transform'});
  }

  function receiptSweep(barEl,textEl,text,kind){
    if(!barEl||!textEl)return;
    if(kind==='complete')desiredState='ok';
    else if(kind==='partial'||kind==='failed')desiredState='glitch';
    else desiredState='idle';
    applyRiveState();
    if(!hasGsap||reduced.matches){textEl.textContent=text;return}
    window.gsap.killTweensOf(barEl);
    if(kind==='partial'||kind==='failed'){
      textEl.textContent=text;
      glitch(barEl);
      return;
    }
    const tl=window.gsap.timeline();
    tl.fromTo(barEl,
      {clipPath:'inset(0 100% 0 0)'},
      {clipPath:'inset(0 0% 0 0%)',duration:0.28,ease:'expo.out',clearProps:'clipPath'},
      0
    );
    scramble(textEl,text,{duration:0.32,speed:0.55});
  }

  function keycapPress(btn){
    if(!btn||!canAnimate())return;
    window.gsap.killTweensOf(btn);
    window.gsap.fromTo(btn,
      {scale:0.95},
      {scale:1,duration:0.2,ease:'back.out(2.8)',clearProps:'transform'}
    );
  }

  function dialogOpen(dlg){
    if(!dlg||!canAnimate())return;
    window.gsap.killTweensOf(dlg);
    window.gsap.fromTo(dlg,
      {scaleY:0.08,scaleX:0.97,opacity:0,transformOrigin:'50% 50%'},
      {scaleY:1,scaleX:1,opacity:1,duration:0.22,ease:'expo.out',clearProps:'transform,opacity'}
    );
  }

  function staggerRows(container){
    if(!container||!canAnimate())return;
    const rows=[...container.querySelectorAll('tr')].slice(0,12);
    if(!rows.length)return;
    window.gsap.killTweensOf(rows);
    window.gsap.fromTo(rows,
      {y:5,opacity:0},
      {y:0,opacity:1,duration:0.18,stagger:0.016,ease:'power2.out',clearProps:'transform,opacity'}
    );
  }

  window.jtcMotion={
    setState(mode){
      desiredState=['idle','syncing','ok','glitch'].includes(mode)?mode:'idle';
      applyRiveState();
    },
    scramble,
    wipeCad,
    glitch,
    receiptSweep,
    keycapPress,
    dialogOpen,
    staggerRows,
  };
})();
