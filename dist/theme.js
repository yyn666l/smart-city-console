(()=>{
  const choices=[['light','明亮蓝'],['dark','深色'],['teal','青绿'],['system','跟随系统']];
  const media=window.matchMedia('(prefers-color-scheme: dark)');
  const reducedMotion=window.matchMedia('(prefers-reduced-motion: reduce)');
  const reducedTransparency=window.matchMedia('(prefers-reduced-transparency: reduce)');
  const forcedColors=window.matchMedia('(forced-colors: active)');
  let preference='light', liquidGlass=false, transitionTimer;
  function apply(value){
    preference=choices.some(([id])=>id===value)?value:'light';
    const actual=preference==='system'?(media.matches?'dark':'light'):preference;
    const root=document.documentElement;
    if(root.dataset.theme&&root.dataset.theme!==actual&&!reducedMotion.matches){
      root.classList.add('theme-changing');
      clearTimeout(transitionTimer);
      transitionTimer=setTimeout(()=>root.classList.remove('theme-changing'),240);
    }
    root.dataset.theme=actual;
    root.dataset.themePreference=preference;
    root.style.colorScheme=actual==='dark'?'dark':'light';
    document.querySelector('meta[name="theme-color"]')?.setAttribute('content',actual==='dark'?'#191918':'#ffffff');
    try{localStorage.setItem('urban-ui-theme',preference);}catch{}
    sync();
    window.dispatchEvent(new CustomEvent('urban-theme-change',{detail:{theme:preference}}));
  }
  function setLiquidGlass(value){
    liquidGlass=value===true;
    document.documentElement.toggleAttribute('data-liquid-glass',liquidGlass&&!reducedTransparency.matches&&!forcedColors.matches);
    sync();
  }
  function sync(){
    for(const el of document.querySelectorAll('[data-liquid-glass-switch]'))el.checked=liquidGlass;
    for(const el of document.querySelectorAll('[data-theme-choice]')){const active=el.dataset.themeChoice===preference;el.classList.toggle('selected',active);el.setAttribute('aria-pressed',String(active));}
    for(const el of document.querySelectorAll('[data-theme-select]'))el.value=preference;
  }
  try{preference=localStorage.getItem('urban-ui-theme')||'light';}catch{}
  window.UrbanTheme={apply,sync,choices,setLiquidGlass,get current(){return preference;},get liquidGlass(){return liquidGlass;}};
  for(const query of [reducedTransparency,forcedColors]){
    query.addEventListener('change',()=>setLiquidGlass(liquidGlass));
  }
  media.addEventListener('change',()=>{if(preference==='system')apply('system');});
  apply(preference);
})();
