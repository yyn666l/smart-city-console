(()=>{
  const choices=[['light','明亮蓝'],['dark','深色'],['teal','青绿'],['system','跟随系统']];
  const media=window.matchMedia('(prefers-color-scheme: dark)');
  const reducedMotion=window.matchMedia('(prefers-reduced-motion: reduce)');
  const reducedTransparency=window.matchMedia('(prefers-reduced-transparency: reduce)');
  const forcedColors=window.matchMedia('(forced-colors: active)');
  const defaultAccents={light:'#2879eb',dark:'#69a8ff',teal:'#188783'};
  const accentSurfaces={
    light:['#ffffff','#f5f5f3','#fafaf8'],
    dark:['#191918','#111110','#20201e'],
    teal:['#ffffff','#f4f7f5','#f8fbf9']
  };
  const validAccent=value=>typeof value==='string'&&/^#[0-9a-f]{6}$/i.test(value)?value.toLowerCase():'';
  const rgb=hex=>hex.slice(1).match(/../g).map(channel=>parseInt(channel,16));
  const mix=(color,target,amount)=>color.map((channel,i)=>Math.round(channel*(1-amount)+target[i]*amount));
  const cssRGB=color=>'rgb('+color.join(', ')+')';
  function luminance(color){
    return color.map(channel=>{
      const value=channel/255;
      return value<=.04045?value/12.92:((value+.055)/1.055)**2.4;
    }).reduce((sum,value,i)=>sum+value*[.2126,.7152,.0722][i],0);
  }
  function contrast(a,b){
    const first=luminance(a),second=luminance(b);
    return (Math.max(first,second)+.05)/(Math.min(first,second)+.05);
  }
  let preference='light',liquidGlass=false,savedAccent='',preview='',transitionTimer;
  function paintAccent(){
    const root=document.documentElement;
    const tokens=['--theme-accent','--theme-accent-soft','--theme-focus','--palette-on-accent'];
    root.toggleAttribute('data-custom-accent',Boolean(preview));
    if(!preview){
      for(const token of tokens)root.style.removeProperty(token);
      return;
    }
    const actual=root.dataset.theme;
    const seed=rgb(preview),white=[255,255,255],black=[0,0,0];
    const surfaces=accentSurfaces[actual].map(rgb);
    const soft=mix(surfaces[0],seed,.13);
    const target=actual==='dark'?white:black;
    const backgrounds=[...surfaces,soft];
    let foreground=seed;
    for(let step=1;step<=20&&backgrounds.some(bg=>contrast(foreground,bg)<5);step++){
      foreground=mix(seed,target,step/20);
    }
    const ink=contrast(white,foreground)>contrast(black,foreground)?white:black;
    const values=[foreground,soft,foreground,ink];
    tokens.forEach((token,i)=>root.style.setProperty(token,cssRGB(values[i])));
  }
  function previewAccent(value){
    preview=validAccent(value);
    paintAccent();
  }
  function setAccent(value){
    savedAccent=validAccent(value);
    previewAccent(savedAccent);
    try{
      if(savedAccent)localStorage.setItem('urban-ui-accent',savedAccent);
      else localStorage.removeItem('urban-ui-accent');
    }catch{}
  }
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
    paintAccent();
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
  try{
    preference=localStorage.getItem('urban-ui-theme')||'light';
    savedAccent=preview=validAccent(localStorage.getItem('urban-ui-accent'));
  }catch{}
  window.UrbanTheme={apply,sync,choices,setLiquidGlass,setAccent,previewAccent,validAccent,
    get current(){return preference;},get liquidGlass(){return liquidGlass;},
    get accent(){return savedAccent;},get defaultAccent(){return defaultAccents[document.documentElement.dataset.theme];}};
  for(const query of [reducedTransparency,forcedColors]){
    query.addEventListener('change',()=>setLiquidGlass(liquidGlass));
  }
  media.addEventListener('change',()=>{if(preference==='system')apply('system');});
  apply(preference);
})();
