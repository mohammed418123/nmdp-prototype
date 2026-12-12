(function(){
  const viewport=window.visualViewport, root=document.documentElement;
  let inset=0, timer;
  function fit(){
    let el=document.activeElement;
    let editing=el&&el.matches('textarea,input:not([type=checkbox]):not([type=radio]),[contenteditable=true]');
    if(!editing){root.style.setProperty('--ime','0px');return}
    let height=Math.min(viewport?viewport.height:innerHeight,innerHeight-inset);
    let top=viewport?viewport.offsetTop:0;
    root.style.setProperty('--ime',Math.max(innerHeight-height,0)+'px');
    const box=el.getBoundingClientRect(), low=top+height-26, high=top+Math.min(100,height*.28);
    if(box.bottom>low || box.top<high){
      let dy=box.top-high-Math.max(0,(low-high-box.height)/2);
      let area=el.closest('aside.side')||window;
      area.scrollBy(0,dy);
    }
  }
  function schedule(){clearTimeout(timer);timer=setTimeout(fit,90)}
  window.nmdpIme=function(n){inset=Math.max(0,Number(n)||0);schedule()};
  ['focusin','focusout','resize','orientationchange'].forEach(e=>window.addEventListener(e,schedule));
  if(viewport)viewport.addEventListener('resize',schedule);
})();
