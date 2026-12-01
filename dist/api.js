'use strict';
// The same frontend can be served as a static preview or by the private API.
// All business mutations in local mode are intercepted before legacy demo handlers.
if(window.URBAN_LOCAL){
(()=>{
 let ready=false, actor=null, pending=false, players=[], disposeMap=null;
 let videoMode='live',vehicleFilter='',videoSection='',managementSection='';
 let savingLiquidGlass=false, savingAccent=false, accentDraft=null, accentRevision=0;
 let storagePolicy,cleanupPreview,historyPreview,storageItemPreview;
 const playback={device:'',day:'',time:'',clips:[],request:0};
 const oldRender=render, oldSettings=settingsPage, renderResourceTree=resourceTreeContent, renderDeviceList=deviceList;
 const roleLabel={admin:'系统管理员',reviewer:'审核人员',operator:'处置人员',viewer:'查看人员'};
 const localDay=()=>state.today||new Date().toLocaleDateString('sv-SE',{timeZone:'Asia/Shanghai'});
 const userHas=(...roles)=>actor&&roles.includes(actor.role);
 const localURL=(url)=>new URL(url,location.origin).href;
 const loader=document.createElement('div');loader.className='workbench-loading';loader.id='access-root';loader.textContent='正在连接业务服务…';document.body.append(loader);
 $('#app').innerHTML='';

 async function api(path,options={}){
   const config={credentials:'same-origin',...options};
   if(config.body&&!(config.body instanceof FormData)){config.headers={'Content-Type':'application/json',...config.headers};config.body=JSON.stringify(config.body);}
   const response=await fetch('/api'+path,config);
   if(!response.ok){let info={};try{info=await response.json();}catch{}const message=typeof info.detail==='string'?info.detail:'请求失败，请稍后重试';if(response.status===401&&ready){ready=false;showAccess(false);}throw new Error(message);}
   return response.status===204?null:response.json();
 }
 async function upload(file,kind){if(!file)return '';const data=new FormData();data.append('file',file);return api('/uploads/'+kind,{method:'POST',body:data});}
 function clearPlayers(){disposeMap?.();disposeMap=null;for(const p of players)p.destroy();players=[];}
 function syncCameras(){
   const previous=cameraViews[activeCameraIndex]?.id;
   cameraViews.splice(0,cameraViews.length,...state.devices.map(d=>({id:d.id,name:d.name,area:d.district,image:'',type:null,device:d})));
   const index=cameraViews.findIndex(camera=>camera.id===previous);
   activeCameraIndex=index>=0?index:0;
   selectedCamera=cameraViews[activeCameraIndex]?.id||'';
 }
 async function refresh(){
   const accentAtRequest=accentRevision;
   const [data,summary]=await Promise.all([api('/bootstrap?compact=true'),api('/events/summary')]);
   viewRead++;
   loadedView='';
   state=data;
   applySummary(summary);
   actor=data.user;
   ready=true;
   const firstSection=deviceSections().find(section=>data.devices.some(device=>deviceMatchesSection(device,section.id)))?.id||deviceSections()[0]?.id||'';
   videoSection ||= firstSection;
   managementSection ||= firstSection;
   if(data.event_kinds)types.splice(0,types.length,...data.event_kinds);
   if(data.settings.districts)districts.splice(0,districts.length,...data.settings.districts);
   const theme=data.preferences?.theme||'light';
   if(UrbanTheme.current!==theme)UrbanTheme.apply(theme);
   if(!savingLiquidGlass)UrbanTheme.setLiquidGlass(data.preferences?.liquidGlass);
   if(!savingAccent&&accentRevision===accentAtRequest){
     UrbanTheme.setAccent(data.preferences?.accentColor);
     if(accentDraft!==null)UrbanTheme.previewAccent(accentDraft);
   }
   syncCameras();
   await render();
 }
 async function mutate(operation,message){if(pending)return;pending=true;try{await operation();closeDialog();await refresh();if(message)toast(message);}catch(error){toast(error.message);}finally{pending=false;}}
 function showAccess(setup){accentDraft=null;UrbanTheme.setAccent(null);UrbanTheme.setLiquidGlass(false);loader.hidden=false;clearPlayers();$('#app').innerHTML='';loader.className='login-shell';loader.innerHTML=`<section class="login-card"><h1>智慧城管平台</h1><p>${setup?'创建系统管理员账号':'城市智能感知与事件处置'}</p><form id="access-form"><div class="field"><label for="access-username">账号</label><input id="access-username" name="username" autocomplete="username" minlength="3" maxlength="60" required value="${setup?'admin':''}"></div>${setup?'<div class="field"><label for="access-name">管理员名称</label><input id="access-name" name="name" value="系统管理员" maxlength="80" required></div>':''}<div class="field"><label for="access-password">密码</label><input id="access-password" name="password" type="password" minlength="${setup?10:1}" maxlength="128" autocomplete="${setup?'new-password':'current-password'}" required></div>${setup?'<div class="field"><label for="access-confirm">确认密码</label><input id="access-confirm" name="confirm" type="password" minlength="10" maxlength="128" autocomplete="new-password" required></div>':''}<div class="login-error" role="alert" id="access-error"></div><button class="button primary" type="submit">${setup?'初始化并进入系统':'登录系统'}</button></form></section>`;$('#access-form').addEventListener('submit',async e=>{e.preventDefault();const fd=new FormData(e.target),button=$('button',e.target);if(setup&&fd.get('password')!==fd.get('confirm')){$('#access-error').textContent='两次密码输入不一致';return;}button.disabled=true;try{await api(setup?'/setup':'/login',{method:'POST',body:{username:fd.get('username'),password:fd.get('password'),name:fd.get('name')}});await refresh();loader.hidden=true;}catch(err){$('#access-error').textContent=err.message;}finally{button.disabled=false;}});$('#access-username').focus();}

 function tableEventParams(){
   return {q:query,kind:typeFilter,status:statusFilter,district:districtFilter};
 }
 function eventView(){
   let params;
   switch(page){
     case 'events':case 'search':params={view:'table',page:tablePage,size:8,...tableEventParams()};break;
     case 'review':params={view:'review',page:reviewPage,size:reviewPageSize,status:reviewTab,q:reviewQuery,focus:reviewTarget};break;
     case 'dedup':case 'upload':params={view:page,page:tablePage,size:12};break;
     case 'overview':case 'video':params={view:'dashboard',size:8,status:queueStatus==='全部'?'':queueStatus};break;
     case 'map':params={view:'map',size:200};break;
     default:return null;
   }
   return {route:page,params:new URLSearchParams(params)};
 }
 const viewKey=view=>view?view.route+'?'+view.params.toString():'';
 const matchesView=(view,key)=>viewKey(view)===key;
 const same=(a,b)=>JSON.stringify(a)===JSON.stringify(b);
 const canPoll=()=>ready&&!document.hidden&&!pending&&!$('.modal')&&!['INPUT','TEXTAREA','SELECT'].includes(document.activeElement?.tagName);
 let loadedView='', viewRead=0, searchTimer, polling=false;
 function draw(){
   if(!ready)return;
   if(page!=='settings'&&accentDraft!==null){
     accentDraft=null;
     UrbanTheme.previewAccent(UrbanTheme.accent);
   }
   clearPlayers();
   oldRender(page==='video'?'video:'+videoMode:page);
   decorate();
 }
 async function readEventView(part, onlyChanged=false, forceDraw=false){
   const requested=eventView();
   if(!requested)return draw();
   const key=viewKey(requested);
   const request=++viewRead;
   try{
     const data=await api('/events?'+requested.params);
     if(request!==viewRead||!ready||!matchesView(eventView(),key)||(onlyChanged&&!canPoll()))return;
     if(onlyChanged&&!forceDraw&&same(data,state.eventList))return;
     state.eventList=data;
     state.events=[...new Map([...data.items,...(data.queue||[])].map(event=>[event.id,event])).values()];
     state.deliveries=data.deliveries||[];
     if(page==='review'){
       if(reviewTarget&&data.items.some(event=>event.id===reviewTarget))reviewSelected=reviewTarget;
       reviewPage=data.page;
       reviewTarget='';
     }else if(['events','search','upload','dedup'].includes(page))tablePage=data.page;
     loadedView=viewKey(eventView());
     if(part==='table'&&$('#event-table'))$('#event-table').innerHTML=eventsTable();
     else if(part==='review'&&$('#review-items'))redrawReview();
     else if(part==='overview'&&$('#main')?.dataset.page==='overview')drawOverviewEvents();
     else draw();
   }catch(error){
     if(request!==viewRead||onlyChanged||!ready||!matchesView(eventView(),key))return;
     if($('#main')?.dataset.page!==page){
       state.eventList=null;
       state.events=[];
       state.deliveries=[];
       draw();
     }
     toast(error.message);
   }
 }
 reloadEventView=(part, debounce=false)=>{
   clearTimeout(searchTimer);
   if(debounce){
     viewRead++;
     searchTimer=setTimeout(()=>readEventView(part),200);
     return;
   }
   return readEventView(part);
 };
 reviewDetailUpdated=()=>decorate();
 render=function(){
   if(!ready)return;
   const key=viewKey(eventView());
   return key&&(key!==loadedView||$('#main')?.dataset.page!==page)?reloadEventView():draw();
 };
 function applySummary(summary){
   state.eventSummary=summary;
   state.today=summary.today;
 }
 function drawOverviewEvents(){
   const metrics=$('.overview-metrics .stats');
   const trend=$('.overview-bottom .chart-body');
   const queue=$('.overview-workspace .alert-queue');
   if(metrics)metrics.outerHTML=workStats();
   if(trend)trend.outerHTML=trendChart();
   if(queue)queue.outerHTML=queuePanel(5);
   $('[data-overview-closed]').textContent=state.eventSummary.trend.at(-1)?.closed||0;
   $('[data-overview-review]').textContent=count('待核查');
   updateWorkNavigation();
 }
 async function pollWorkspace(){
   if(polling||!canPoll())return;
   const route=page;
   if(!['overview','upload','devices','video'].includes(route))return;
   polling=true;
   try{
     if(route==='video'){
       if(videoMode==='live'){await loadJobs();await loadRecordingStatus();}
       return;
     }
     if(route==='upload'){await readEventView(undefined,true);return;}
     const [devices, summary]=await Promise.all([api('/devices'),route==='overview'?api('/events/summary'):null]);
     if(page!==route||!canPoll())return;
     const deviceChanged=!same(devices,state.devices);
     const summaryChanged=summary&&!same(summary,state.eventSummary);
     if(deviceChanged){state.devices=devices;syncCameras();}
     if(summaryChanged)applySummary(summary);
     if(route==='overview')await readEventView(deviceChanged?undefined:'overview',true,deviceChanged||summaryChanged);
     else if(deviceChanged)draw();
   }catch{}finally{polling=false;}
 }

 workStats=function(){const online=state.devices.filter(d=>d.online).length,today=state.eventSummary.trend.at(-1)?.found||0;return stats([['今日发现事件',today,'件','按北京时间统计','events'],['待人工审核',count('待审核'),'件','等待人工核实','review'],['处置任务',count('处置中')+count('待核查'),'件',`处置中 ${count('处置中')} · 待核查 ${count('待核查')}`,'check'],['设备在线',online,`/ ${state.devices.length} 台`,`在线率 ${(online/Math.max(1,state.devices.length)*100).toFixed(1)}%`,'devices']]);};
 basicStats=workStats;
 donut=function(){const {total,by_kind}=state.eventSummary;const kinds=[...new Set([...types,...Object.keys(by_kind)])];let offset=0;return `<div class="donut-layout"><div class="donut"><svg viewBox="0 0 140 140"><circle cx="70" cy="70" r="52" fill="none" stroke="#eef2f8" stroke-width="13"/>${kinds.map((t,i)=>{const n=(by_kind[t]||0),len=total?n/total*326.7:0,result=`<circle cx="70" cy="70" r="52" fill="none" stroke="${colors[i%colors.length]}" stroke-width="13" stroke-dasharray="${len} ${326.7-len}" stroke-dashoffset="${-offset}"/>`;offset+=len;return result;}).join('')}</svg><div class="donut-center">${total}<small>事件总数</small></div></div><div class="donut-legend">${kinds.map((t,i)=>`<div><i style="background:${colors[i%colors.length]}"></i>${esc(t)}<b>${(by_kind[t]||0)}</b></div>`).join('')}</div></div>`;};
 trendChart=function(){const trend=state.eventSummary.trend,days=trend.map(day=>day.date),found=trend.map(day=>day.found),closed=trend.map(day=>day.closed);const max=Math.max(5,...found,...closed),points=values=>values.map((v,i)=>`${35+i*59},${126-v/max*100}`).join(' ');return `<div class="chart-body"><div class="chart-legend"><span><i></i>事件发现</span><span><i></i>事件结案</span></div><svg class="trend-chart" viewBox="0 0 420 160" aria-label="近七日事件统计">${[26,76,126].map((y,i)=>`<path class="chart-grid" d="M30 ${y}H400"/><text class="chart-text" x="3" y="${y}">${Math.round(max*(2-i)/2)}</text>`).join('')}<polyline points="${points(found)}" fill="none" stroke="#4088ed" stroke-width="2"/><polyline points="${points(closed)}" fill="none" stroke="#62bca4" stroke-width="2"/>${days.map((d,i)=>`<text class="chart-text" x="${25+i*59}" y="148">${d.slice(5)}</text>`).join('')}</svg></div>`;};
 rankings=function(){return `<div class="rank-list">${districts.map((d,i)=>{const entry=state.eventSummary.by_district[d],rate=entry?.total?Math.round(entry.closed/entry.total*100):0;return `<div class="rank-item"><span class="rank-index">${i+1}</span><span>${esc(d)}</span><div class="progress"><i style="width:${rate}%"></i></div><span>${rate}%</span></div>`;}).join('')}</div>`;};
 function deviceSections(){
   return state.device_sections||[];
 }
 function sectionForDevice(device){
   const sections=deviceSections();
   return sections.find(section=>section.types.includes(device?.type))?.id||sections[0]?.id||'';
 }
 function deviceMatchesSection(device,section){
   return !section||sectionForDevice(device)===section;
 }
 function devicesForSection(section){
   return state.devices.filter(device=>deviceMatchesSection(device,section));
 }
 overviewDeviceSummary=function(){
   return `<section class="panel overview-device-summary">
     ${panelHead('设备运行概况','<a class="text-button" href="#devices">设备台账 →</a>')}
     <div class="overview-device-sections">${deviceSections().map(section=>{
       const devices=devicesForSection(section.id);
       const online=devices.filter(device=>device.online).length;
       return `<button class="button overview-device-section" type="button" data-action="overview-video-section" data-id="${esc(section.id)}">
         <span><strong>${esc(section.label)}</strong><small>设备 ${devices.length} 台 · 在线 ${online} 台</small></span>
         ${icon('right')}
       </button>`;
     }).join('')}</div>
   </section>`;
 };
 function sectionButtons(active,action){
   const sections=deviceSections();
   if(!sections.length)return '';
   return `<div class="device-section-buttons" role="group" aria-label="采集板块">
     ${sections.map(section=>{
       const count=devicesForSection(section.id).length;
       return `<button type="button" class="button small ${active===section.id?'primary':''}" data-action="${action}" data-id="${esc(section.id)}" aria-pressed="${active===section.id}">${esc(section.label)} <span>${count}</span></button>`;
     }).join('')}
   </div>`;
 }
 function switchVideoSection(section){
   videoSection=section;
   vehicleFilter='';
   cameraGroup='all';
   resourceQuery='';
   const index=cameraViews.findIndex(camera=>deviceMatchesSection(camera.device,section));
   if(index!==-1){
     activeCameraIndex=index;
     selectedCamera=cameraViews[index].id;
   }
 }
 deviceList=()=>renderDeviceList(devicesForSection(managementSection));
 function cameraLabel(device){
   return [device.vehicle_no,device.camera_view,device.name].filter(Boolean).join(' · ');
 }
 function vehicleCameras(){
   return cameraViews.filter(camera=>deviceMatchesSection(camera.device,videoSection)&&
     (!vehicleFilter||camera.device.vehicle_no===vehicleFilter));
 }
 function visibleCameras(){
   return vehicleCameras().filter(camera=>cameraGroup==='all'||camera.area===cameraGroup);
 }
 function selectedFeed(){
   const visible=visibleCameras(),current=cameraViews[activeCameraIndex];
   return visible.includes(current)?current:visible[0];
 }
 function recordingControls(device){
   if(!device)return '';
   const rec=device.recording||{};
   const labels={off:'录像未开启',starting:'录像启动中',recording:'正在录像',stopping:'正在结束录像',retrying:'等待重连'};
   const toggle=userHas('admin')&&device.sourceConfigured
     ? `<button type="button" class="button small" data-action="local-recording" data-id="${esc(device.id)}" data-enabled="${!rec.enabled}">${rec.enabled?'停止录像':'开启录像'}</button>`:'';
   return `<span role="status">${esc(rec.error||labels[rec.state]||labels.off)}</span>${toggle}`;
 }
 async function loadRecordingStatus(){
   const root=$('#recording-controls');
   if(!root)return;
   const latest=new Map((await api('/devices')).map(device=>[device.id,device.recording]));
   for(const device of state.devices){if(latest.has(device.id))device.recording=latest.get(device.id);}
   if(root.isConnected)root.innerHTML=recordingControls(selectedFeed()?.device);
 }
 function playbackPage(){
   return `<section class="panel">${panelHead('历史回放')}
     <form id="recording-search" class="form-body playback-search">
       <div class="field"><label for="recording-device">车辆 / 通道</label><select id="recording-device" name="device"><option value="">请选择通道</option></select></div>
       <div class="field"><label for="recording-day">录像日期</label><input id="recording-day" name="day" type="date" value="${esc(playback.day||localDay())}" required></div>
       <div class="field"><label for="recording-time">起始时间</label><input id="recording-time" name="time" type="time" value="${esc(playback.time)}" step="1"></div>
       <button class="button primary" type="submit">查询录像</button>
     </form>
     <div class="playback-body">
       <video id="recording-player" class="recording-player" aria-label="历史录像" controls playsinline preload="metadata" hidden></video>
       <div id="recording-result" role="status" class="local-empty">正在查询录像</div>
       <div class="table-wrap"><table><thead><tr><th>开始时间</th><th>结束时间</th><th>文件大小</th><th>操作</th></tr></thead><tbody id="recording-clips"></tbody></table></div>
     </div>
   </section>`;
 }
 const recordingClock=new Intl.DateTimeFormat('zh-CN',{timeZone:'Asia/Shanghai',hourCycle:'h23',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',second:'2-digit'});
 function playRecording(index,seek=0){
   const clip=playback.clips[index],player=$('#recording-player');
   if(!clip||!player)return;
   player.hidden=false;
   player.muted=true;
   player.onloadedmetadata=()=>{
     if(seek>0&&seek<player.duration)player.currentTime=seek;
     player.play().catch(()=>{});
   };
   player.onended=()=>playRecording(index+1);
   player.onerror=()=>{if(player.isConnected)$('#recording-result').textContent='录像播放失败';};
   player.src=localURL(clip.url);
   $('#recording-result').textContent=`${recordingClock.format(clip.start*1000)} 至 ${recordingClock.format(clip.end*1000)}`;
 }
 async function loadPlayback(form,play=false){
   if(!form)return;
   const request=++playback.request,player=$('#recording-player'),fields=new FormData(form);
   player.pause();
   player.removeAttribute('src');
   player.load();
   player.hidden=true;
   playback.clips=[];
   $('#recording-result').textContent='正在查询录像';
   $('#recording-clips').replaceChildren();
   playback.device=fields.get('device')||playback.device;
   playback.day=fields.get('day');
   playback.time=fields.get('time');
   let data;
   try{
     data=await api('/recordings?'+new URLSearchParams({day:playback.day,device:playback.device}));
   }catch(error){
     if(form.isConnected&&request===playback.request)$('#recording-result').textContent=error.message;
     return;
   }
   if(!form.isConnected||request!==playback.request)return;
   playback.device=data.device;
   playback.clips=data.clips;
   $('#recording-device').innerHTML=data.sources.map(device=>
     `<option value="${esc(device.id)}" ${device.id===data.device?'selected':''}>${esc(cameraLabel(device))}</option>`
   ).join('')||'<option value="">暂无通道</option>';
   $('#recording-result').textContent=data.clips.length?`共 ${data.clips.length} 段录像`:'暂无录像';
   $('#recording-clips').innerHTML=data.clips.map((clip,index)=>`<tr>
     <td>${recordingClock.format(clip.start*1000)}</td><td>${recordingClock.format(clip.end*1000)}</td>
     <td>${(clip.size/1048576).toFixed(1)} MB</td>
     <td><button type="button" class="text-button" data-action="local-play-recording" data-id="${index}">播放</button></td>
   </tr>`).join('');
   if(play&&playback.time){
     const requested=Date.parse(`${playback.day}T${playback.time}+08:00`)/1000;
     const index=data.clips.findIndex(clip=>clip.end>requested);
     if(index>=0)playRecording(index,Math.max(0,requested-data.clips[index].start));
     else $('#recording-result').textContent='指定时间后暂无录像';
   }
 }
 function modelMappingRow(modelClass='', eventKind=''){
   return `<div class="model-mapping-row">
     <label><span>问题类别</span><input name="event_kind" list="model-event-kinds" value="${esc(eventKind)}" placeholder="如 垃圾箱满溢" autocomplete="off"></label>
     <label><span>模型类别名或编号（选填）</span><input name="model_class" value="${esc(modelClass)}" placeholder="与问题类别同名可留空" autocomplete="off" spellcheck="false"></label>
     <button type="button" class="button small" data-action="remove-model-mapping">移除</button>
   </div>`;
 }
 function modelConfigForm(){
   const entries=Object.entries(state.ai.class_map||{});
   return `<form id="model-config-form" class="form-body">
     <div class="field">
       <label for="local-model-select">当前模型</label>
       <select id="local-model-select" name="model_id" disabled><option value="">正在加载模型列表</option></select>
     </div>
     <details id="model-mapping" class="model-mapping" aria-describedby="model-mapping-help">
       <summary>模型类别映射</summary>
       <p id="model-mapping-help">模型和平台类别同名时，只填问题类别。名称不同时，填写模型里的类别名或编号。</p>
       <datalist id="model-event-kinds">${types.map(kind=>`<option value="${esc(kind)}"></option>`).join('')}</datalist>
       <div id="model-mappings">${entries.length?entries.map(([modelClass,eventKind])=>modelMappingRow(modelClass,eventKind)).join(''):modelMappingRow()}</div>
       <button type="button" class="button small" data-action="add-model-mapping">${icon('plus')}添加对应关系</button>
     </details>
     <div class="model-config-actions">
       <button type="submit" class="button primary" disabled>${icon('check')}保存模型配置</button>
       <button type="button" class="button" data-action="local-ai-settings">${icon('settings')}识别参数</button>
     </div>
   </form>`;
 }
 function readModelMapping(form){
   const mappings=new Map();
   const focusMappingField=field=>{
     $('#model-mapping',form).open=true;
     field.focus();
   };
   for(const row of $$('.model-mapping-row',form)){
     const label=$('[name="model_class"]',row),kind=$('[name="event_kind"]',row);
     const modelClass=label.value===label.defaultValue?label.value:label.value.trim();
     const eventKind=kind.value.trim();
     if(!modelClass.trim()&&!eventKind)continue;
     if(!eventKind){
       focusMappingField(kind);
       throw new Error('请填写问题类别');
     }
     if(!types.includes(eventKind)){
       focusMappingField(kind);
       throw new Error('请先在「问题上报类别」中新增该类别');
     }
     const modelKey=modelClass.trim()?modelClass:eventKind;
     if(mappings.has(modelKey)){
       focusMappingField(modelClass.trim()?label:kind);
       throw new Error('同一个模型类别只能配置一次');
     }
     mappings.set(modelKey,eventKind);
   }
   return Object.fromEntries(mappings);
 }
 function eventKindForm(){
   return `<section class="panel" style="margin-top:18px">${panelHead('问题上报类别')}
     <form id="event-kind-form" class="form-body">
       <div class="kind-list">${types.map(kind=>tag(esc(kind),'blue')).join('')}</div>
       <div class="field"><label for="event-kind-name">类别名称</label><input id="event-kind-name" name="name" maxlength="32" required></div>
       <button class="button primary" type="submit">新增类别</button>
     </form>
   </section>`;
 }
 cameraWall=function(){const list=visibleCameras(),chosen=selectedFeed();let views=screenLayout===1?(chosen?[chosen]:[]):[...(chosen?[chosen]:[]),...list.filter(c=>c.id!==chosen?.id)].slice(0,screenLayout);while(views.length<screenLayout)views.push(null);return `<div class="camera-wall layout-${screenLayout}">${views.map((c,i)=>{if(!c)return `<div class="monitor-feed offline-feed">${icon('camera')}<small>暂无视频资源</small>${userHas('admin')?button('添加视频点位','local-device','plus','small'):''}</div>`;const status=c.device.stream;return `<div class="monitor-feed live-camera ${i===0?'active':''}" data-action="select-feed" data-index="${cameraViews.indexOf(c)}"><div class="feed-label"><span><i class="dot" style="background:${status?.running?'#6cddab':'#a2afbf'}"></i>${esc(cameraLabel(c.device))}</span><span>${esc(c.id.slice(-6))}</span></div>${status?.ready?`<video class="stream-video" data-stream="${esc(status.url)}" autoplay muted playsinline controls></video>`:`<div class="stream-loader">${icon('video')}<span>${status?.running?'视频连接中…':'预览未启动'}</span>${!status?.running&&userHas('admin','operator','reviewer')?`<button class="button small" data-action="local-start" data-device="${c.id}">启动预览</button>`:''}</div>`}<span class="feed-number">${i+1}</span></div>`;}).join('')}</div>`;};
 videoTools=function(){const d=selectedFeed()?.device;return `<div class="wall-tools">${button('抓拍当前画面','local-snapshot','camera','small')}${button('放大当前画面','local-enlarge','expand','small')}${d?.stream?.running?`<button class="button small" data-action="local-stop" data-device="${d.id}">停止当前预览</button>`:''}${userHas('admin')?button('启动识别','local-detect','cpu','small'):''}<span id="recording-controls" class="recording-controls">${recordingControls(d)}</span></div>`;};
 resourceTreeContent=()=>renderResourceTree(vehicleCameras(),camera=>cameraLabel(camera.device));
 workVideo=function(){
   const tabs=button('实时监控','local-live','video',videoMode==='live'?'primary':'')+button('历史回放','local-history','search',videoMode==='history'?'primary':'');
   const header=pageHeader('视频智能巡查','',tabs+(userHas('admin')?button('识别参数','local-ai-settings','settings'):'')+(userHas('admin','reviewer','operator')?button('人工上报','manual-event','plus'):''));
   if(videoMode==='history')return header+playbackPage();
   const vehicles=[...new Set(devicesForSection(videoSection).map(device=>device.vehicle_no).filter(Boolean))];
   const vehicleSelect=vehicles.length?`<label class="vehicle-filter">车辆 <select id="live-vehicle-filter" aria-label="车辆"><option value="">全部车辆</option>${vehicles.map(vehicle=>`<option value="${esc(vehicle)}" ${vehicle===vehicleFilter?'selected':''}>${esc(vehicle)}</option>`).join('')}</select></label>`:'';
   return header+sectionButtons(videoSection,'select-video-section')+vehicleSelect+`<div class="surveillance">${resourceTree()}<div><section class="panel monitor-panel">${panelHead('视频预览',layoutButtons())}${cameraWall()}${videoTools()}</section><section class="panel recognition-info">${panelHead('事件抓拍记录')}<div class="capture-strip">${state.events.slice(0,8).map(e=>`<div class="capture-item" role="button" tabindex="0" data-action="open-review" data-id="${e.id}"><img src="${eventImage(e)}" alt="现场图片"><div><span>${e.type}</span><span>${e.source==='人工登记'?'人工登记':e.confidence+'%'}</span></div><small>${e.date} ${e.time}</small></div>`).join('')||'<div class="local-empty">暂无事件记录</div>'}</div></section><section class="panel event-records">${panelHead('识别任务',state.history_cleanup&&userHas('admin')?`<button type="button" class="button small" data-action="open-history-cleanup" data-scope="detection_jobs">清理任务</button>`:'')}<div id="detection-job-list" class="task-table"><div class="local-empty">暂无任务</div></div></section></div>${queuePanel(5)}</div>`;};
 function deviceLocationRows(){
   return state.devices.filter(d=>Number.isFinite(d.latitude)&&Number.isFinite(d.longitude)).map(d=>
     `<tr><td>${esc(d.name)}</td><td>${d.longitude.toFixed(6)}</td><td>${d.latitude.toFixed(6)}</td><td>${esc(d.location)}</td><td>${esc(UrbanMaps.locationLabel(d))}</td></tr>`
   ).join('')||'<tr><td colspan="5" class="empty">暂无已定位设备</td></tr>';
 }
 mapPage=function(){return pageHeader('城市感知地图','',button('刷新','refresh','refresh'))+`<section class="panel">${panelHead('设备空间位置')}<div class="local-map" id="spatial-map" aria-label="城市感知地图"></div><div class="table-wrap"><table><thead><tr><th>点位名称</th><th>经度</th><th>纬度</th><th>位置</th><th>定位更新</th></tr></thead><tbody id="device-location-rows">${deviceLocationRows()}</tbody></table></div></section>`;};
 uploadPage=function(){const {rows,controls}=pagedEventRows(state.events,12);return pageHeader('事件上报管理','',button('批量上报','report-all','upload','primary'))+`<section class="panel">${panelHead("上报队列")}<div class="table-wrap" role="region" aria-label="上报队列" tabindex="0"><table class="event-queue-table"><thead><tr><th>事件编号</th><th>事件类型</th><th>位置</th><th>上报状态</th><th>重试次数</th><th>操作</th></tr></thead><tbody>${rows.map(e=>{const d=state.deliveries.find(task=>task.event_id===e.id),names={queued:'等待上报',sending:'正在上报',retrying:'等待重试',failed:'上报失败',succeeded:'上报成功'};return `<tr><td>${eventCellText(e.id)}</td><td>${eventCellText(e.type)}</td><td>${eventCellText(e.location)}</td><td>${tag(names[d?.state]||'待上报',d?.state==='succeeded'?'green':d?.state==='failed'?'red':'blue')}${d?.error?`<div class="subtle" style="margin-top:8px">${eventCellText(d.error)}</div>`:''}</td><td>${d?.attempts||0}</td><td>${d?.state==='failed'?`<button class="text-button" data-action="local-retry" data-id="${d.id}">重试</button>`:`<button class="text-button" data-action="report-one" data-id="${e.id}" ${d?'disabled':''}>上报</button>`}</td></tr>`;}).join('')||'<tr><td colspan="6" class="empty">暂无已审核事件</td></tr>'}</tbody></table></div>${controls}</section>`;};
 dedupPage=function(){const {rows,controls}=pagedEventRows(state.events,12);return pageHeader('重复事件管理','')+`<div class="split"><section class="panel duplicate-panel">${panelHead("重复发现记录")}<div class="table-wrap" role="region" aria-label="重复发现记录" tabindex="0"><table class="event-queue-table"><thead><tr><th>事件编号</th><th>类型</th><th>位置</th><th>合并次数</th><th>操作</th></tr></thead><tbody>${rows.map(e=>`<tr><td>${eventCellText(e.id)}</td><td>${eventCellText(e.type)}</td><td>${eventCellText(e.location)}</td><td>${e.duplicateCount}</td><td><button class="text-button" data-action="detail" data-id="${e.id}">查看</button></td></tr>`).join('')||'<tr><td colspan="5" class="empty">暂无重复发现记录</td></tr>'}</tbody></table></div>${controls}</section><section class="panel">${panelHead('去重规则')}<form id="rule-form" class="form-body"><div class="field"><label>时间窗口（秒）</label><input type="number" name="seconds" min="10" max="86400" value="${state.rules.seconds}" required></div><div class="field"><label>距离阈值（米）</label><input type="number" name="meters" min="1" max="1000" value="${state.rules.meters}" required></div><div class="field"><label>图像相似度阈值</label><input type="number" name="similarity" min="0.5" max="1" step="0.01" value="${state.rules.similarity}" required></div><label class="check-row"><input name="enabled" type="checkbox" ${state.rules.enabled?'checked':''}>启用事件合并</label><button class="button primary">保存规则</button></form></section></div>`;};
 settingsPage=function(){return pageHeader('系统设置','',button('账号管理','local-users','review')+`<a class="button" href="/api/backup">${icon('download')}数据备份</a>`)+`<section class="panel">${panelHead('基本设置')}<form id="settings-form" class="form-body"><div class="form-grid"><div class="field"><label>平台名称</label><input name="name" value="${esc(state.settings.name)}" required maxlength="80"></div><div class="field"><label>管理单位</label><input name="department" value="${esc(state.settings.department)}" required maxlength="80"></div></div><label class="check-row"><input type="checkbox" name="autoReport" ${state.settings.autoReport?'checked':''}>审核通过后自动上报</label><button class="button primary">保存设置</button></form></section><div class="backend-panels"><section class="panel">${panelHead('上报接口配置')}<form id="report-config-form" class="form-body"><div class="field"><label>接口地址</label><input name="url" type="url" value="${esc(state.reporting.url||'')}" placeholder="https://"></div><div class="field"><label>访问令牌</label><input name="token" type="password" autocomplete="new-password" placeholder="留空保留原令牌"></div><div class="field"><label>超时秒数</label><input name="timeout" type="number" min="2" max="60" value="${state.reporting.timeout||15}"></div><label class="check-row"><input name="enabled" type="checkbox" ${state.reporting.enabled?'checked':''}>启用事件上报</label><button class="button primary">保存上报配置</button></form></section><section class="panel">${panelHead('本地模型配置')}<form id="local-model-form" class="form-body"><div class="field"><label>上传模型</label><input name="file" type="file" accept=".pt,.onnx" class="form-file"></div><button class="button" type="submit">上传模型</button></form>${modelConfigForm()}</section></div><section class="panel" style="margin-top:18px">${panelHead('运行状态')}<div class="service-state" id="system-status"></div></section>`;};
 chartPage=function(){return pageHeader('统计分析','',button('导出统计','export-stats','download'))+workStats()+`<div class="split"><section class="panel">${panelHead('近七日事件趋势')}${trendChart()}</section><section class="panel">${panelHead('事件类型分布')}${donut()}</section></div><div class="split" style="margin-top:18px"><section class="panel">${panelHead('区域结案率')}${rankings()}</section><section class="panel">${panelHead('事件处置状态')}<div class="security-list">${['待审核','处置中','待核查','已结案','已驳回'].map(s=>`<div><span>${s}</span><b>${count(s)} 件</b></div>`).join('')}</div></section></div>`;};
 reportPage=function(){return pageHeader('运行报告','',button('下载运行日报','daily-report','download','primary'))+`<div class="report-cards">${[['事件明细报表','导出事件编号、时间、位置与处置状态。','export-all'],['操作审计记录','导出账号操作与业务流转记录。','export-audit'],['运行统计','导出事件与设备运行汇总。','export-stats']].map(([t,p,a])=>`<section class="panel report-card">${icon('report')}<h3>${t}</h3><p>${p}</p>${button('下载',a,'download')}</section>`).join('')}</div><section class="panel" style="margin-top:18px">${panelHead('操作记录',state.history_cleanup&&userHas('admin')?`<button type="button" class="button small" data-action="open-history-cleanup" data-scope="audit">清理日志</button>`:'')}<div class="table-wrap"><table><thead><tr><th>北京时间</th><th>操作人</th><th>操作内容</th><th>关联记录</th></tr></thead><tbody>${state.audit.map(a=>`<tr><td>${a.time}</td><td>${esc(a.actor)}</td><td>${esc(a.action)}</td><td>${esc(a.target)}</td></tr>`).join('')}</tbody></table></div></section>`;};

 const cloudProviders={openai:{label:'OpenAI',base:'https://api.openai.com/v1',model:'',placeholder:'https://api.openai.com/v1'},siliconflow:{label:'硅基流动',base:'https://api.siliconflow.cn/v1',model:'',placeholder:'https://api.siliconflow.cn/v1'},aliyun:{label:'阿里云百炼',base:'',model:'qwen3-vl-plus',placeholder:'https://工作空间ID.cn-beijing.maas.aliyuncs.com/compatible-mode/v1'},zhipu:{label:'智谱 BigModel',base:'https://open.bigmodel.cn/api/paas/v4',model:'glm-4.6v',placeholder:'https://open.bigmodel.cn/api/paas/v4'},custom:{label:'自定义兼容接口',base:'',model:'',placeholder:'https://your-api.example/v1'}};
 function themeControl(){return `<label class="theme-control"><span>主题</span><select data-theme-select aria-label="更换主题">${UrbanTheme.choices.map(([id,label])=>`<option value="${id}" ${UrbanTheme.current===id?'selected':''}>${label}</option>`).join('')}</select></label>`;}
 function themePanel(){return `<section class="panel theme-panel" style="margin:0 0 18px">${panelHead('外观主题')}<div class="theme-options">${UrbanTheme.choices.map(([id,label])=>`<button type="button" class="theme-choice ${UrbanTheme.current===id?'selected':''}" data-theme-choice="${id}" aria-pressed="${UrbanTheme.current===id}"><span class="theme-preview ${id}"></span><strong>${label}</strong></button>`).join('')}</div>${palettePanel()}<label class="appearance-glass"><span>液态玻璃</span><input type="checkbox" role="switch" data-liquid-glass-switch ${UrbanTheme.liquidGlass?'checked':''}><span class="glass-track" aria-hidden="true"></span></label></section>`;}
 const accentSwatches=[
   ['海蓝','#2879eb'],['青绿','#00877e'],['翡翠','#228653'],['靛紫','#7853d6'],
   ['玫红','#c73572'],['琥珀','#bc710f'],['石墨','#687080']
 ];
 function palettePanel(){
   const color=accentDraft??UrbanTheme.accent;
   const picker=color||UrbanTheme.defaultAccent;
   return `<div class="theme-palette">
     <h3>主题调色盘</h3>
     <div class="theme-swatches" role="group" aria-label="预设颜色">
       ${accentSwatches.map(([label,value])=>`<button type="button" class="theme-swatch" data-accent-swatch="${value}" style="--swatch-color:${value}" aria-label="${label}" title="${label}" aria-pressed="${value===color}"><span></span></button>`).join('')}
     </div>
     <div class="palette-controls">
       <label class="palette-color"><input type="color" value="${picker}" data-accent-picker>自定义颜色</label>
       <label class="palette-hex">HEX <input type="text" value="${color}" placeholder="${UrbanTheme.defaultAccent}" maxlength="7" autocomplete="off" spellcheck="false" data-accent-hex aria-describedby="palette-status"></label>
       <div class="palette-actions">
         <button type="button" class="button" data-accent-reset>恢复默认</button>
         <button type="button" class="button primary" data-accent-save>保存配色</button>
       </div>
     </div>
     <p class="palette-status" id="palette-status" role="status"></p>
   </div>`;
 }
 function syncPalette(){
   const picker=$('[data-accent-picker]');
   if(!picker)return;
   const hex=$('[data-accent-hex]');
   const value=accentDraft??UrbanTheme.accent;
   const dirty=value!==UrbanTheme.accent;
   const invalid=hex.getAttribute('aria-invalid')==='true';
   const pickerColor=value||UrbanTheme.defaultAccent;
   if(picker.value!==pickerColor)picker.value=pickerColor;
   hex.placeholder=UrbanTheme.defaultAccent;
   picker.disabled=hex.disabled=savingAccent;
   for(const swatch of $$('[data-accent-swatch]')){
     swatch.setAttribute('aria-pressed',String(swatch.dataset.accentSwatch===value));
     swatch.disabled=savingAccent;
   }
   $('[data-accent-reset]').disabled=savingAccent||(!value&&!invalid);
   $('[data-accent-save]').disabled=savingAccent||!dirty||invalid;
   $('#palette-status').textContent=invalid?'请输入六位 HEX 颜色，例如 #2879eb。':savingAccent?'正在保存…':dirty?'预览中，保存后应用到账户。':'';
 }
 function stageAccent(color,{keepText=false}={}){
   const hex=$('[data-accent-hex]');
   if(!hex||savingAccent)return;
   accentDraft=color===UrbanTheme.accent?null:color;
   if(!keepText)hex.value=color;
   hex.removeAttribute('aria-invalid');
   UrbanTheme.previewAccent(color);
   syncPalette();
 }
 async function saveAccent(){
   if(savingAccent||accentDraft===null)return;
   const account=actor.id;
   accentRevision++;
   savingAccent=true;
   syncPalette();
   try{
     const result=await api('/preferences',{method:'PUT',body:{accentColor:accentDraft||null}});
     if(!ready||actor.id!==account)return;
     state.preferences={...state.preferences,accentColor:result.accentColor};
     accentDraft=null;
     UrbanTheme.setAccent(result.accentColor);
     const hex=$('[data-accent-hex]');
     if(hex)hex.value=UrbanTheme.accent;
     toast('主题配色已保存');
   }catch(error){
     if(ready&&actor.id===account)toast(error.message);
   }finally{accentRevision++;savingAccent=false;syncPalette();}
 }
 function cloudPanel(){const c=state.cloud_ai||{},provider=cloudProviders[c.provider]?c.provider:'custom',preset=cloudProviders[provider];return `<section class="panel cloud-model-panel" style="margin-bottom:18px">${panelHead('云端视觉模型',tag(c.enabled?'已启用':'未启用',c.enabled?'green':'gray'))}<form id="cloud-model-form" class="form-body"><div class="form-grid"><div class="field"><label for="cloud-provider">服务提供方</label><select id="cloud-provider" name="provider">${Object.entries(cloudProviders).map(([id,p])=>`<option value="${id}" ${provider===id?'selected':''}>${p.label}</option>`).join('')}</select></div><div class="field"><label for="cloud-format">接口格式</label><input id="cloud-format" value="OpenAI（Chat Completions）" readonly></div><div class="field"><label for="cloud-base-url">API 地址</label><input id="cloud-base-url" name="base_url" type="url" maxlength="2000" value="${esc(c.base_url??preset.base)}" placeholder="${esc(preset.placeholder)}"></div><div class="field"><label for="cloud-key">API 密钥</label><input id="cloud-key" name="api_key" type="password" maxlength="4000" autocomplete="new-password" placeholder="${c.has_key?'已保存，留空保留原密钥':'填写 API 密钥'}"><span class="cloud-key-state">${c.has_key?'密钥已加密保存':'尚未配置密钥'}</span></div><div class="field"><label for="cloud-model-name">视觉模型名称</label><input id="cloud-model-name" name="model" list="cloud-model-options" maxlength="160" value="${esc(c.model||'')}" placeholder="填写支持图片输入的模型 ID"><datalist id="cloud-model-options"></datalist></div><div class="field"><label for="cloud-sample-interval">采样间隔（秒）</label><input id="cloud-sample-interval" name="sample_interval" type="number" min="5" max="3600" value="${c.sample_interval||15}" required></div><div class="field"><label for="cloud-timeout">请求超时（秒）</label><input id="cloud-timeout" name="timeout" type="number" min="5" max="120" value="${c.timeout||45}" required></div><div class="field"><label for="cloud-max-tokens">最大输出 Token</label><input id="cloud-max-tokens" name="max_tokens" type="number" min="128" max="4096" value="${c.max_tokens||1200}" required></div></div><label class="check-row"><input type="checkbox" name="clear_key">清除已保存的密钥</label><label class="check-row"><input type="checkbox" name="enabled" ${c.enabled?'checked':''}>启用云端识别</label><label class="check-row cloud-consent"><input type="checkbox" name="allow_images" ${c.allow_images?'checked':''}>允许将所选点位的抓拍图片发送到此模型服务</label><div class="cloud-actions"><button class="button primary" type="submit">保存云端配置</button><button class="button" type="button" data-action="cloud-list-models">获取模型列表</button><button class="button" type="button" data-action="cloud-test">测试视觉连接</button></div><div class="cloud-test-status" id="cloud-test-status" role="status" aria-live="polite"></div></form></section>`;}
 function installOptions(){const heading=$('.page-header');if(!heading)return;heading.insertAdjacentHTML('afterend',themePanel()+(userHas('admin')?`<section class="panel" style="margin-bottom:18px">${panelHead('识别引擎')}<form class="engine-row" id="engine-form"><label for="model-engine">当前引擎</label><div class="model-engine-switch"><select name="engine" id="model-engine"><option value="local" ${state.ai.engine!=='cloud'?'selected':''}>本地模型</option><option value="cloud" ${state.ai.engine==='cloud'?'selected':''}>云端视觉模型</option></select><button class="button primary" type="submit">保存引擎选择</button></div></form></section>${cloudPanel()}`:''));}
 function readCloudForm(){const form=$('#cloud-model-form');if(!form)throw new Error('请先打开云端模型设置');const fd=new FormData(form);return {provider:fd.get('provider'),base_url:fd.get('base_url'),api_key:fd.get('api_key'),model:fd.get('model'),timeout:Number(fd.get('timeout')),sample_interval:Number(fd.get('sample_interval')),max_tokens:Number(fd.get('max_tokens')),enabled:fd.has('enabled'),allow_images:fd.has('allow_images'),clear_key:fd.has('clear_key')};}
 async function cloudAction(kind){const root=$('#cloud-test-status'),form=$('#cloud-model-form');if(!root||!form)return;const controls=$$('.cloud-actions button',form);controls.forEach(b=>b.disabled=true);root.className='cloud-test-status';root.textContent=kind==='models'?'正在获取模型列表…':'正在测试视觉连接…';try{const result=await api('/cloud/'+kind,{method:'POST',body:readCloudForm()});root.className='cloud-test-status success';if(kind==='models'){$('#cloud-model-options').innerHTML=result.models.map(id=>`<option value="${esc(id)}"></option>`).join('');root.textContent=`已获取 ${result.models.length} 个模型，请选择支持图片输入的模型。`;}else root.textContent='视觉连接测试成功';}catch(error){root.className='cloud-test-status error';root.textContent=error.message;}finally{controls.forEach(b=>b.disabled=false);}}
 async function chooseTheme(value){const previous=UrbanTheme.current;UrbanTheme.apply(value);try{const data=await api('/preferences',{method:'PUT',body:{theme:value}});state.preferences={...state.preferences,theme:data.theme};}catch(err){UrbanTheme.apply(previous);toast(err.message);}}
 async function chooseLiquidGlass(value){
   if(savingLiquidGlass){UrbanTheme.sync();return;}
   const previous=UrbanTheme.liquidGlass;
   savingLiquidGlass=true;
   UrbanTheme.setLiquidGlass(value);
   try{
     const result=await api('/preferences',{method:'PUT',body:{liquidGlass:value}});
     state.preferences={...state.preferences,liquidGlass:result.liquidGlass};
     if(ready)UrbanTheme.setLiquidGlass(result.liquidGlass);
   }catch(error){
     if(ready)UrbanTheme.setLiquidGlass(previous);
     toast(error.message);
   }finally{savingLiquidGlass=false;}
 }
 window.addEventListener('urban-theme-change',()=>syncPalette());
 document.addEventListener('input',event=>{
   if(!ready||savingAccent)return;
   const input=event.target;
   if(input.matches('[data-accent-picker]'))stageAccent(input.value);
   if(input.matches('[data-accent-hex]')){
     const text=input.value.trim();
     const value=UrbanTheme.validAccent(text.startsWith('#')?text:'#'+text);
     if(text&&!value){input.setAttribute('aria-invalid','true');syncPalette();return;}
     stageAccent(value,{keepText:true});
   }
 });
 document.addEventListener('click',event=>{
   const control=event.target.closest('[data-accent-swatch],[data-accent-reset],[data-accent-save]');
   if(!ready||!control||control.disabled)return;
   if(control.hasAttribute('data-accent-save'))saveAccent();
   else stageAccent(control.dataset.accentSwatch||'');
 },true);
 document.addEventListener('change',event=>{
   if(ready&&event.target.matches('[data-liquid-glass-switch]'))chooseLiquidGlass(event.target.checked);
 });
 document.addEventListener('change',e=>{if(!ready)return;if(e.target.matches('[data-theme-select]')){e.stopImmediatePropagation();chooseTheme(e.target.value);}if(e.target.id==='cloud-provider'){const preset=cloudProviders[e.target.value];if(preset){const form=$('#cloud-model-form');form.elements.namedItem('base_url').value=preset.base;form.elements.namedItem('base_url').placeholder=preset.placeholder;form.elements.namedItem('model').value=preset.model;form.elements.namedItem('api_key').value='';form.elements.namedItem('enabled').checked=false;form.elements.namedItem('allow_images').checked=false;form.elements.namedItem('clear_key').checked=true;$('.cloud-key-state',form).textContent='请为当前服务填写密钥';}}},true);
 document.addEventListener('change',e=>{
   if(!ready||e.target.id!=='live-vehicle-filter')return;
   vehicleFilter=e.target.value;
   cameraGroup='all';
   const cameras=vehicleCameras();
   const first=cameras.find(camera=>camera.device.camera_view==='全景')||cameras[0];
   if(first){activeCameraIndex=cameraViews.indexOf(first);selectedCamera=first.id;}
   render();
 },true);
 document.addEventListener('click',e=>{const button=e.target.closest('[data-theme-choice]');if(ready&&button){e.preventDefault();e.stopImmediatePropagation();chooseTheme(button.dataset.themeChoice);}},true);
 function decorate(){
   const badge=$('.demo-badge');if(badge)badge.remove();
   const user=$('.product-user');if(user&&!user.dataset.signedIn){user.dataset.signedIn='true';user.innerHTML=`${themeControl()}<span class="auth-role">${esc(roleLabel[actor.role])}</span><span class="avatar">${esc(actor.name.slice(0,1))}</span><span>${esc(actor.name)}</span><button class="text-button" data-action="local-password">修改密码</button><button class="text-button" data-action="local-logout">退出</button><button class="icon-button mobile-menu" data-action="menu" aria-label="展开导航" aria-controls="work-navigation" aria-expanded="false">${icon('menu')}</button>`;}
   for(const t of $$('.sidebar-bottom .local-version,.sidebar-bottom .env-status'))t.innerHTML='<span>智慧城管平台</span><span class="local-version">v3.2</span>';
   const d=state.events.find(e=>e.id===reviewSelected);
   if(page==='review'){for(const box of $$('.case-evidence .bbox'))box.remove();if(d?.boxes?.length&&d.imageWidth&&d.imageHeight){const figure=$('.case-evidence figure');for(const box of d.boxes){const el=document.createElement('div');el.className='actual-box';el.style.cssText=`left:${box[0]/d.imageWidth*100}%;top:${box[1]/d.imageHeight*100}%;width:${(box[2]-box[0])/d.imageWidth*100}%;height:${(box[3]-box[1])/d.imageHeight*100}%`;el.innerHTML=`<small>${esc(d.type)} ${d.confidence}%</small>`;figure?.append(el);}}}
   if(page==='devices')$('#device-list')?.parentElement.insertAdjacentHTML('afterbegin',sectionButtons(managementSection,'select-management-section'));
   if(page==='devices'&&userHas('admin')){
     $('.header-actions')?.insertAdjacentHTML('beforeend',button('MediaMTX 接收','media-receiver-open','video'));
   }
   if(page==='events'&&userHas('admin','reviewer','operator')){
     $('.header-actions')?.insertAdjacentHTML('afterbegin',button('人工上报','manual-event','plus','primary'));
   }
   if(page==='search'&&state.history_cleanup&&userHas('admin')){
     $('.header-actions')?.insertAdjacentHTML('afterbegin',button('清理历史数据','open-history-cleanup'));
   }
   if(page==='overview'){for(const b of $$('.mini-summary span'))if(b.textContent.includes('本地演示'))b.remove();}
   if(!userHas('admin'))for(const a of $$('[data-action="add-device"],[data-action="local-device"],[data-action="local-users"]'))a.disabled=true;
   if(actor.role==='viewer')for(const a of $$('[data-action="transition"],[data-action="manual-event"],[data-action="report-one"],[data-action="report-all"],[data-action="local-snapshot"]'))a.disabled=true;
   if(actor.role==='operator')for(const a of $$('[data-action="transition"]'))if(a.dataset.status!=='待核查')a.disabled=true;
   for(const video of $$('video[data-stream]'))attachPlayer(video);
   if(page==='settings'&&userHas('admin')){
     $('#main').insertAdjacentHTML('beforeend',eventKindForm()+UrbanMaps.form(state.map||{})+
       `<section id="storage-settings" class="panel storage-settings" hidden></section>`);
     loadSettingsExtras();
   }if(page==='settings'&&!userHas('admin'))for(const el of $$('input,textarea,select,form button,[href="/api/backup"]')){if('disabled' in el)el.disabled=true;else el.removeAttribute('href');}
   if(page==='settings'){installOptions();syncPalette();}
   UrbanTheme.sync();if(page==='video'){if(videoMode==='history')loadPlayback($('#recording-search')).catch(error=>toast(error.message));else loadJobs();}if(page==='map')initSpatialMap();if(page==='report')$('.header-actions').innerHTML='<a class="button primary" href="/api/reports/daily.pdf">导出日报 PDF</a><a class="button" href="/api/reports/events.xlsx">导出事件 Excel</a>';
 }
 function attachPlayer(el){const url=localURL(el.dataset.stream),play=()=>{el.muted=true;el.play().catch(()=>{});};el.muted=true;el.preload='auto';el.addEventListener('canplay',play,{once:true});if(window.Hls?.isSupported()){const hls=new Hls({maxBufferLength:8,liveSyncDurationCount:2});hls.on(Hls.Events.MANIFEST_PARSED,play);hls.loadSource(url);hls.attachMedia(el);players.push(hls);}else if(el.canPlayType('application/vnd.apple.mpegurl')){el.src=url;play();}}
 function initSpatialMap(){
   const root=$('#spatial-map');
   if(root)disposeMap=UrbanMaps.mount(root,state.map||{},state.devices,state.events,()=>api('/map/browser'));
 }

 function storageSize(bytes){
   if(bytes<1024)return String(bytes)+' B';
   if(bytes>=1073741824)return `${(bytes/1073741824).toFixed(2)} GiB`;
   if(bytes>=1048576)return `${(bytes/1048576).toFixed(1)} MiB`;
   return `${Math.round(bytes/1024)} KiB`;
 }
 const storageGroups={
   database:['数据库与日志','清理选中的业务记录。'],
   recordings:['历史录像','选择录像片段或删除本项。'],
   uploads:['上传素材','仍被引用的素材会保留内容，供关联项目使用。'],
   evidence:['事件证据','仍被事件引用的证据会保留内容。'],
   models:['识别模型','当前使用的模型会保留内容。'],
   backups:['备份','选择备份文件或删除本项。'],
   streams:['预览缓存','正在播放的缓存会保留到预览结束。'],
   other:['其他文件','此处可清理平台日志。']
 };
 function storageSettings(info, total, itemCleanup){
   const {policy}=info;
   const last=info.lastCleanup?new Date(info.lastCleanup*1000).toLocaleString('zh-CN',{timeZone:'Asia/Shanghai'}):'暂无';
   return `${panelHead('存储管理',tag('磁盘剩余 '+storageSize(info.freeBytes),'blue'))}
     <form id="storage-form" class="form-body">
       <div class="storage-overview">
         <p>平台文件占用 <strong>${storageSize(total)}</strong> · 磁盘总容量 ${storageSize(info.totalBytes)}</p>
         <dl>${Object.entries(storageGroups).map(([key,[label]])=>`<div>
           <dt>${label}</dt><dd>${storageSize(info.bytesByType[key])}</dd>
           ${itemCleanup?`<div class="storage-item-action"><button type="button" class="button small"
             data-action="${key==='database'?'open-history-cleanup':'preview-storage-item'}" data-id="${key}"
             aria-label="清理${label}">${key==='database'?'清理历史记录':'单独清理'}</button></div>`:''}
         </div>`).join('')}</dl>
       </div>
       <fieldset class="model-mapping storage-retention">
         <legend>过期清理规则</legend>
         <div class="form-grid">
           <div class="field">
             <label class="check-row"><input type="checkbox" name="recordings" ${policy.recordings?'checked':''}>过期录像</label>
             <label for="recording-days">录像保留天数</label>
             <input id="recording-days" name="recording_days" type="number" min="1" max="3650" value="${policy.recording_days}" required>
           </div>
           <div class="field">
             <label class="check-row"><input type="checkbox" name="backups" ${policy.backups?'checked':''}>过期站内备份</label>
             <label for="backup-days">备份保留天数</label>
             <input id="backup-days" name="backup_days" type="number" min="1" max="3650" value="${policy.backup_days}" required>
           </div>
         </div>
         <p>最近一份可读取的备份会保留。</p>
         <label class="check-row"><input type="checkbox" name="automatic" ${policy.automatic?'checked':''}>每天自动清理</label>
       </fieldset>
       <div class="model-config-actions">
         <button type="submit" class="button primary">保存清理设置</button>
         <button type="button" class="button" data-action="preview-storage-cleanup">预览过期清理</button>
       </div>
       <p class="subtle">上次清理 ${last}</p>
     </form>`;
 }
 function readStoragePolicy(form){
   const fields=new FormData(form);
   return {
     recordings:fields.has('recordings'),recording_days:Number(fields.get('recording_days')),
     backups:fields.has('backups'),backup_days:Number(fields.get('backup_days')),
     automatic:fields.has('automatic')
   };
 }
 const historyScopeLabels={events:'事件',deliveries:'上报记录',detection_jobs:'识别任务',audit:'操作日志'};
 function showHistoryCleanup(scope=''){
   const filter=scope
     ? `<input type="hidden" name="scopes" value="${scope}">`
     : `<div class="field"><label for="history-record-id">记录编号（选填）</label><input id="history-record-id" name="record_id" maxlength="128"></div>
       ${Object.entries(historyScopeLabels).map(([key,label])=>
         `<label class="check-row"><input type="checkbox" name="scopes" value="${key}">${label}</label>`
       ).join('')}`;
   modal(scope?'清理'+historyScopeLabels[scope]:'清理历史数据',`<form id="history-cleanup-form" class="form-body" data-scope="${scope}">
     <div class="field">
       <label for="history-cleanup-before">按创建日期截止（选填，北京时间）</label>
       <input id="history-cleanup-before" type="date" name="before">
     </div>
     ${filter}
     <button class="button primary" type="submit">预览清理</button></form>`,button('取消','close'));
 }
 function showHistoryPreview(preview,scoped=false){
   historyPreview=preview;
   const scopes=scoped?preview.scopes:Object.keys(historyScopeLabels);
   const count=scopes.reduce((total,key)=>total+preview.counts[key],0);
   const summary=scopes.map(key=>`${historyScopeLabels[key]} ${preview.counts[key]} 条`).join(' · ');
   const title=scoped?'确认清理'+historyScopeLabels[scopes[0]]:'确认清理历史数据';
   modal(title,`<p>${preview.before?'截止日期 '+esc(preview.before)+'（不含当天）':'全部日期'}${preview.record_id?' · '+esc(preview.record_id):''}</p>
     <p>${summary}</p>
     <p>${count?'确认删除以上范围内的记录？':'暂无符合条件的记录。'}</p>`,
     button('取消','close')+(count?button('确认清理','confirm-history-cleanup','','danger'):''));
 }
 function showStorageItemPreview(preview){
   preview={offset:0,...preview};
   storageItemPreview=preview;
   const [label,description]=storageGroups[preview.group];
   const files=preview.files.map((file,index)=>`<li><span>${esc(file.name)}${file.retained?'（关联内容保留）':''}</span><div>
     <b>${storageSize(file.bytes)}</b> ${file.preview_token?`<button type="button" class="button small" data-action="preview-storage-file" data-id="${index}">删除此项</button>`:''}
     </div></li>`).join('');
   modal('清理'+label,`<p>${description}</p>
     <form id="storage-item-search" class="model-config-actions">
       <input name="q" type="search" maxlength="200" aria-label="按文件名筛选" placeholder="按文件名筛选" value="${esc(preview.query||'')}">
       <button type="submit" class="button small">筛选</button>
     </form>
     <p>${preview.count?`符合条件 ${preview.count} 项 · 预计释放 ${storageSize(preview.bytes)}`:'暂无可清理的文件'}</p>
     ${preview.retained?`<p>其中 ${preview.retained} 项的内容仍供关联项目使用。</p>`:''}
     ${files?`<ul class="storage-preview-files">${files}</ul>`:''}
     ${preview.count>30?`<div class="model-config-actions">
       <button class="button small" data-action="storage-item-page" data-id="${Math.max(0,preview.offset-30)}" ${preview.offset?'':'disabled'}>上一页</button>
       <span>第 ${Math.floor(preview.offset/30)+1} 页 · 共 ${Math.ceil(preview.count/30)} 页</span>
       <button class="button small" data-action="storage-item-page" data-id="${preview.offset+30}" ${preview.offset+30>=preview.count?'disabled':''}>下一页</button>
     </div>`:''}`,
     button('关闭','close')+(preview.preview_token?button('确认清理全部结果','confirm-storage-item','','danger'):''));
 }
 function showCleanupPreview(preview){
   cleanupPreview=preview;
   const {recordings,backups}=preview.items;
   const count=recordings.count+backups.count;
   modal('手动清理',`<p>过期录像 ${recordings.count} 段 · 过期站内备份 ${backups.count} 份</p>
     <p>${count?'预计释放 '+storageSize(recordings.bytes+backups.bytes):'暂无符合保留规则的文件'}</p>`,
     button('关闭','close')+(count?button('确认清理','confirm-storage-cleanup','','danger'):''));
 }
 async function loadSettingsExtras(){
   const select=$('#local-model-select'),statusRoot=$('#system-status'),storageRoot=$('#storage-settings');
   const [models,system]=await Promise.allSettled([api('/models'),api('/system')]);
   if(!statusRoot?.isConnected)return;
   if(models.status==='fulfilled'&&select?.isConnected){
     select.innerHTML='<option value="">请选择模型</option>'+models.value.map(model=>
       `<option value="${esc(model.id)}" ${state.ai.model_id===model.id?'selected':''}>${esc(model.filename.replace(/^yolo[-_]?(?=[^.])/i,''))}</option>`
     ).join('');
     select.disabled=false;
     $('#model-config-form button[type="submit"]').disabled=false;
   }else if(select){
     select.options[0].textContent='模型列表加载失败';
   }
   if(system.status!=='fulfilled'){
     statusRoot.textContent=system.reason.message;
     return;
   }
   const status=system.value;
   statusRoot.innerHTML=`<span>视频服务 <b>${status.ffmpeg?'可用':'未配置'}</b></span><span>推理引擎 <b>${status.aiRuntime?'可用':'未配置'}</b></span><span>数据库 <b>${esc(status.database)}</b></span><span>文件占用 <b>${storageSize(status.storageBytes)}</b></span>`;
   if(storageRoot&&status.storage){
     storagePolicy=status.storage.policy;
     storageRoot.innerHTML=storageSettings(status.storage,status.storageBytes,status.storageItems);
     storageRoot.hidden=false;
   }
 }
 async function loadJobs(){
   const root=$('#detection-job-list');
   if(!root)return;
   let jobs;
   try{jobs=await api('/detection');}catch{return;}
   if(!root.isConnected)return;
   const states={queued:'等待执行',running:'运行中',completed:'已完成',failed:'失败',stopped:'已停止',interrupted:'已中断'};
   const rows=jobs.map(job=>{
     const id=esc(job.id);
     const error=job.error?.replace(/(识别任务失败)\s*[（(][A-Za-z_][\w.]*[）)]/,'$1');
     const stop=userHas('admin')&&['running','queued'].includes(job.state)
       ? `<button type="button" class="text-button" data-action="local-stop-job" data-id="${id}">停止</button>` : '';
     const remove=state.history_cleanup&&userHas('admin')
       ? `<button type="button" class="button small danger" data-action="preview-job-cleanup" data-id="${id}">删除</button>` : '';
     return `<tr><td>${esc(job.id.slice(-8))}</td><td>${job.engine==='cloud'?'云端':'本地'}</td>
       <td>${esc(states[job.state]||job.state)}${error?'<br>'+esc(error):''}</td>
       <td>${job.frames||0}</td><td>${job.events||0}</td><td>${stop} ${remove}</td></tr>`;
   }).join('');
   root.innerHTML=rows
     ? `<table><thead><tr><th>任务编号</th><th>引擎</th><th>状态</th><th>分析帧数</th><th>生成事件</th><th>操作</th></tr></thead><tbody>${rows}</tbody></table>`
     : '<div class="local-empty">暂无识别任务</div>';
 }

 function districtOptions(selected){
   return `<option value="" disabled ${districts.includes(selected)?'':'selected'}>请选择区县</option>`+districtOptionGroups(selected);
 }
 function showReceiver(){
   modal('MediaMTX 接收',`<div id="media-receiver-status" aria-live="polite"><div class="local-empty">正在读取接收状态…</div></div>`,
     button('刷新','media-receiver-refresh','refresh')+button('关闭','close'),true);
   loadReceiver();
 }
 async function loadReceiver(){
   const root=$('#media-receiver-status');
   if(!root||root.dataset.loading)return;
   root.dataset.loading='true';
   try{
     const {streams}=await api('/media-receiver');
     if(!root.isConnected)return;
     const rows=streams.map(stream=>{
       const name=esc(stream.name);
       const tracks=stream.tracks.map(track=>[track.codec,track.width&&track.height?`${track.width} × ${track.height}`:''].filter(Boolean).join(' ')).join(' / ');
       const state=stream.online?'在线':stream.available?'备用画面':'等待推流';
       const preview=stream.device
         ?`<button type="button" class="text-button" data-action="media-receiver-preview" data-id="${esc(stream.device.id)}" ${stream.available?'':'disabled'}>观看预览</button>`
         :`<button type="button" class="text-button" data-action="media-receiver-add" data-name="${name}" data-source="${esc(stream.rtsp_url)}">加入采集设备</button>`;
       const control=stream.session
         ?`<button type="button" class="text-button" data-action="media-receiver-disconnect" data-name="${name}" data-session="${esc(stream.session)}">断开推流</button>`:'';
       return `<tr><td><strong>${name}</strong>${stream.device?`<br><small>${esc(stream.device.name)}</small>`:''}</td>
         <td>${state}</td><td>${esc(stream.protocol||'—')}</td><td>${esc(tracks||'—')}</td><td>${esc(stream.readers)}</td>
         <td>${preview} ${stream.device?`<button type="button" class="text-button" data-action="mobile-location-open" data-id="${esc(stream.device.id)}">手机定位</button>`:''} ${control}</td></tr>`;
     }).join('');
     const content=`<p>接收服务在线 · ${streams.filter(stream=>stream.online).length} 路正在推流</p>`+(rows?
       `<div class="table-wrap"><table><thead><tr><th>流名称</th><th>状态</th><th>协议</th><th>画质</th><th>取流数</th><th>操作</th></tr></thead><tbody>${rows}</tbody></table></div>`:
       '<div class="local-empty">暂无接收流</div>');
     if(root.innerHTML!==content&&!root.contains(document.activeElement))root.innerHTML=content;
   }catch(error){
     if(root.isConnected)root.innerHTML=`<div class="local-empty">${esc(error.message)}</div>`;
   }finally{delete root.dataset.loading;}
 }
 async function startDevicePreview(id){
   if(!id)throw new Error('请先添加视频点位');
   const path='/devices/'+encodeURIComponent(id);
   await api(path+'/start',{method:'POST'});
   await refresh();
   toast('正在准备视频');
   for(let i=0;i<15;i++){
     await new Promise(resolve=>setTimeout(resolve,1000));
     const stream=await api(path+'/stream');
     if(stream.ready){await refresh();return;}
     if(!stream.running)throw new Error('视频连接失败，请检查视频源');
   }
   throw new Error('视频尚未就绪，请检查视频源后重试');
 }

 function deviceTypeOptions(device){
   const sections=deviceSections();
   const available=sections.flatMap(section=>section.types);
   if(!available.length)available.push('固定摄像头','车载采集','电动车巡查');
   const section=page==='video'?videoSection:managementSection;
   const selected=device?.type||sections.find(item=>item.id===section)?.types[0]||available[0];
   if(!available.includes(selected))available.push(selected);
   return available.map(type=>`<option value="${esc(type)}" ${type===selected?'selected':''}>${esc(type)}</option>`).join('');
 }
 function deviceForm(device,source=''){modal(device?.id?'编辑设备':'添加视频点位',`<form id="local-device-form"><input name="id" type="hidden" value="${device?.id||''}"><div class="form-grid"><div class="field"><label>点位名称</label><input name="name" required maxlength="120" value="${esc(device?.name||'')}"></div><div class="field"><label>发生位置</label><input name="location" required maxlength="120" value="${esc(device?.location||'')}"></div><div class="field"><label for="device-district">所属区县</label><select id="device-district" name="district" required>${districtOptions(device?.district)}</select></div><div class="field"><label for="device-type">设备类型</label><select id="device-type" name="type">${deviceTypeOptions(device)}</select></div><div class="field"><label>接入协议</label><select name="protocol">${['本地视频','RTSP','RTMP','HTTP','GB/T 28181','ONVIF'].map(p=>`<option ${device?.protocol===p?'selected':''}>${p}</option>`).join('')}</select></div><div class="form-grid"><div class="field"><label for="device-vehicle">车辆编号</label><input id="device-vehicle" name="vehicle_no" maxlength="40" value="${esc(device?.vehicle_no||'')}"></div><div class="field"><label for="device-view">视频视角</label><select id="device-view" name="camera_view"><option value="">请选择</option>${['全景','前向','后向','左侧','右侧','其他'].map(view=>`<option ${device?.camera_view===view?'selected':''}>${view}</option>`).join('')}</select></div></div><div class="field"><label>视频流地址</label><input name="source" type="password" autocomplete="new-password" placeholder="rtsp:// 或 http://" value="${esc(source)}"></div><div class="field"><label>经度</label><input type="number" name="longitude" min="-180" max="180" step="any" value="${device?.longitude??''}"></div><div class="field"><label>纬度</label><input type="number" name="latitude" min="-90" max="90" step="any" value="${device?.latitude??''}"></div></div><div class="field"><label>本地视频文件</label><input type="file" name="video" class="form-file" accept=".mp4,.mkv,.mov,.avi,.ts"></div><div class="upload-progress" id="device-upload-status"></div><button type="submit" class="button primary">保存设备</button></form>`);}
 async function userDialog(){const users=await api('/users');modal('账号管理',`<div class="table-wrap"><table><thead><tr><th>账号</th><th>姓名</th><th>角色</th><th>状态</th><th>操作</th></tr></thead><tbody>${users.map(u=>`<tr><td>${esc(u.username)}</td><td>${esc(u.name)}</td><td>${roleLabel[u.role]}</td><td>${u.active?'启用':'停用'}</td><td><button class="text-button" data-action="local-toggle-user" data-id="${u.id}" data-active="${u.active}" ${u.id===actor.id?'disabled':''}>${u.active?'停用':'启用'}</button></td></tr>`).join('')}</tbody></table></div><form id="local-user-form" style="margin-top:20px"><div class="form-grid"><div class="field"><label>账号</label><input name="username" minlength="3" maxlength="60" required></div><div class="field"><label>姓名</label><input name="name" maxlength="80" required></div><div class="field"><label>初始密码</label><input type="password" name="password" minlength="10" maxlength="128" autocomplete="new-password" required></div><div class="field"><label>角色</label><select name="role">${Object.entries(roleLabel).map(([v,l])=>`<option value="${v}">${l}</option>`).join('')}</select></div></div><button class="button primary">创建账号</button></form>`,button('关闭','close'),true);}

 document.addEventListener('click',e=>{if(ready&&e.target.closest('video'))e.stopPropagation();},true);
 function mobileLocationDialog(id){
   modal('手机定位接入',`<p>新版 App 在推流时自动关联此设备。手机开启位置上报并授权后，可在城市感知地图查看位置。</p>
     <details><summary>旧版 App 接入码</summary>
     <form id="mobile-location-pair-form" data-device="${esc(id)}">
       <div class="field"><label for="phone-platform-url">手机可访问的平台地址</label><input id="phone-platform-url" type="url" required value="${esc(location.origin)}"></div>
       <p class="subtle">局域网接入时，填写服务器内网 IP 和网站端口。生成新接入码后，旧码立即失效。</p>
       <button class="button primary" type="submit">生成接入码</button>
     </form><div id="mobile-location-code"></div></details>`,
     `<button class="button" data-action="mobile-location-enable" data-id="${esc(id)}">允许自动定位</button><button class="button" data-action="mobile-location-revoke" data-id="${esc(id)}">停用定位上报</button>`+button('关闭','close'));
 }
 document.addEventListener('submit',async event=>{
   if(event.target.id!=='mobile-location-pair-form'||!ready)return;
   event.preventDefault();
   event.stopImmediatePropagation();
   const form=event.target;
   const button=form.querySelector('button');
   button.disabled=true;
   try{
     const endpoint=new URL($('#phone-platform-url').value);
     if(!['http:','https:'].includes(endpoint.protocol)||endpoint.username||endpoint.password||endpoint.search||endpoint.hash)throw new Error('请输入手机可访问的 HTTP 或 HTTPS 平台地址');
     const {token}=await api('/devices/'+encodeURIComponent(form.dataset.device)+'/mobile-location-token',{method:'POST'});
     if(!form.isConnected)return;
     const code=new URL(endpoint.href.replace(/\/$/,'')+'/api/mobile-location');
     code.hash=token;
     $('#mobile-location-code').innerHTML=`<div class="field"><label for="phone-location-code">定位接入码</label><textarea id="phone-location-code" rows="3" readonly></textarea></div><button class="button" data-action="mobile-location-copy">复制接入码</button>`;
     $('#phone-location-code').value=code.href;
   }catch(error){toast(error.message);}
   finally{if(button.isConnected)button.disabled=false;}
 },true);
 const actions=new Set(['overview-video-section','select-video-section','select-management-section','mobile-location-open','mobile-location-enable','mobile-location-revoke','mobile-location-copy','media-receiver-open','media-receiver-refresh','media-receiver-add','media-receiver-preview','media-receiver-disconnect','media-receiver-confirm','transition','add-device','device-detail','device-toggle','local-delete-device','local-confirm-delete-device','local-live','local-history','local-recording','local-play-recording','manual-event','local-device','capture-selected','snapshot','enlarge-selected','local-enlarge','local-snapshot','refresh','report-one','report-all','export-events','export-all','export-stats','toggle-ai','local-ai-settings','ai-parameters','reset-demo','confirm-reset','export-audit','daily-report','evidence-expand','local-users','local-toggle-user','add-model-mapping','remove-model-mapping','preview-storage-cleanup','confirm-storage-cleanup','preview-storage-item','storage-item-page','preview-storage-file','confirm-storage-item','local-delete-event','local-confirm-delete-event','open-history-cleanup','preview-job-cleanup','confirm-history-cleanup','local-start','local-stop','local-detect','local-stop-job','local-password','local-logout','local-retry','cloud-test','cloud-list-models']);
 document.addEventListener('click',e=>{const el=e.target.closest('[data-action]');if(!el||el.disabled||!ready||!actions.has(el.dataset.action))return;e.preventDefault();e.stopImmediatePropagation();const a=el.dataset.action,id=el.dataset.id,selected=selectedFeed()?.device;
 (async()=>{try{switch(a){
 case 'mobile-location-open':mobileLocationDialog(id);break;
 case 'mobile-location-enable':
   await api('/devices/'+encodeURIComponent(id)+'/mobile-location-token',{method:'PUT'});
   closeDialog();toast('已允许自动定位');break;
 case 'mobile-location-revoke':
   await api('/devices/'+encodeURIComponent(id)+'/mobile-location-token',{method:'DELETE'});
   closeDialog();toast('定位上报已停用');break;
 case 'mobile-location-copy':{
   const code=$('#phone-location-code');
   if(navigator.clipboard?.writeText)await navigator.clipboard.writeText(code.value);
   else{code.focus();code.select();if(!document.execCommand('copy'))throw new Error('请长按或选中接入码复制');}
   toast('接入码已复制');break;
 }
 case 'overview-video-section':
   videoMode='live';
   switchVideoSection(id);
   location.hash='#video';
   break;
 case 'select-video-section':switchVideoSection(id);render();break;
 case 'select-management-section':managementSection=id;tablePage=1;render();break;
 case 'media-receiver-open':showReceiver();break;
 case 'media-receiver-refresh':await loadReceiver();break;
 case 'media-receiver-add':
   deviceForm({name:el.dataset.name.slice(0,120),protocol:'RTSP',type:el.dataset.name.startsWith('patrol-')?'电动车巡查':undefined},el.dataset.source);
   break;
 case 'media-receiver-preview':{
   if(!cameraViews.some(camera=>camera.id===id))await refresh();
   const index=cameraViews.findIndex(camera=>camera.id===id);
   if(index<0)throw new Error('设备已移除，请刷新后重试');
   closeDialog();
   videoMode='live';switchVideoSection(sectionForDevice(cameraViews[index].device));
   activeCameraIndex=index;selectedCamera=id;
   if(page==='video')render();else location.hash='#video';
   await startDevicePreview(id);
   break;
 }
 case 'media-receiver-disconnect':{
   const {name,session}=el.dataset;
   modal('断开 RTMP／SRT 推流',`<p>断开「${esc(name)}」的当前推流会话。手机 App 启用了自动重连时，可能重新上线。</p>`,
     button('返回接收列表','media-receiver-open')+`<button type="button" class="button danger" data-action="media-receiver-confirm" data-name="${esc(name)}" data-session="${esc(session)}">确认断开</button>`);
   break;
 }
 case 'media-receiver-confirm':
   el.disabled=true;
   try{
     await api('/media-receiver/disconnect',{method:'POST',body:{name:el.dataset.name,session:el.dataset.session}});
     showReceiver();
     toast('当前推流会话已断开');
   }finally{if(el.isConnected)el.disabled=false;}
   break;
 case 'refresh':await refresh();toast('已刷新');break;
 case 'add-device':case 'local-device':deviceForm();break;
 case 'device-detail':{const d=state.devices.find(d=>d.id===id);modal('设备详情',`<dl class="detail-info">${[['设备编号',d.id],['名称',d.name],['位置',d.location],['类型',d.type],['协议',d.protocol],['状态',d.stream.running?'预览运行中':'预览未启动']].map(([k,v])=>`<div><dt>${k}</dt><dd>${esc(v)}</dd></div>`).join('')}</dl>`,button('关闭','close')+`<button class="button" data-action="local-history" data-id="${esc(d.id)}">历史回放</button>`+(userHas('admin')?`<button class="button" data-action="local-edit-device" data-id="${d.id}">编辑设备</button>${d.sourceConfigured&&['RTSP','RTMP'].includes(d.protocol)?`<button class="button" data-action="mobile-location-open" data-id="${esc(d.id)}">手机定位</button>`:''}`:''));break;}
 case 'device-toggle':break;
 case 'local-live':videoMode='live';render();break;
 case 'local-history':
   closeDialog();
   videoMode='history';
   playback.device=id||selected?.id||playback.device;
   if(page==='video')render();else location.hash='#video';
   break;
 case 'local-recording':
   await api(`/devices/${encodeURIComponent(id)}/recording`,{method:'PUT',body:{enabled:el.dataset.enabled==='true'}});
   await loadRecordingStatus();
   break;
 case 'local-play-recording':playRecording(Number(id));break;
 case 'local-delete-device':{
   const device=state.devices.find(item=>item.id===id);
   if(!device)throw new Error('设备不存在');
   modal('删除设备',`<p>确认删除设备“${esc(device.name)}”？</p>`,
     button('取消','close')+`<button type="button" class="button danger" data-action="local-confirm-delete-device" data-id="${esc(device.id)}">确认删除</button>`);
   break;
 }
 case 'local-confirm-delete-device':
   await mutate(()=>api(`/devices/${encodeURIComponent(id)}`,{method:'DELETE'}),'设备已删除');
   break;
 case 'manual-event':modal('人工上报',`<form id="local-event-form"><div class="form-grid"><div class="field"><label for="manual-event-kind">问题类别</label><select id="manual-event-kind" name="type" required><option value="" selected disabled>请选择问题类别</option>${types.map(t=>`<option>${esc(t)}</option>`).join('')}</select></div><div class="field"><label for="report-district">所属区县</label><select id="report-district" name="district" required>${districtOptions(selected?.district)}</select></div></div><div class="field"><label>发生位置</label><input name="location" maxlength="200" required value="${esc(selected?.location||'')}"></div><div class="field"><label>采集设备</label><select name="device"><option value="">人工巡查</option>${state.devices.map(d=>`<option value="${d.id}" ${selected?.id===d.id?'selected':''}>${esc(d.name)}</option>`).join('')}</select></div><div class="field"><label>问题描述</label><textarea name="note" rows="3" maxlength="2000" required></textarea></div><div class="field"><label>现场照片</label><input name="image" type="file" class="form-file" accept="image/jpeg,image/png,image/webp"></div><button class="button primary">提交上报</button></form>`);break;
 case 'transition':{const row=state.events.find(x=>x.id===id),note=$('#event-note').value.trim(),department=$('#dispatch-dept')?.value||row.department,priority=$('#case-priority')?.value||row.priority;await mutate(()=>api('/events/'+id+'/transition',{method:'POST',body:{status:el.dataset.status,note,department,priority,version:row.version}}),'事件状态已更新');break;}
 case 'local-start':await startDevicePreview(el.dataset.device||selected?.id);break;
 case 'local-stop':await mutate(()=>api('/devices/'+el.dataset.device+'/stop',{method:'POST'}),'已停止预览');break;
 case 'capture-selected':case 'snapshot':case 'local-snapshot':if(!selected)throw new Error('请先选择设备');{const shot=await api('/devices/'+selected.id+'/snapshot',{method:'POST'});const a=document.createElement('a');a.href=shot.url;a.download='现场抓拍.jpg';a.click();toast('抓拍已保存');break;}
 case 'local-enlarge':case 'enlarge-selected':if(!selected)throw new Error('请先选择设备');modal(selected.name,selected.stream.ready?`<video data-stream="${selected.stream.url}" style="width:100%;background:#14263a" autoplay muted controls playsinline></video>`:'<div class="local-empty">请先启动视频预览</div>',button('关闭','close'),true);for(const v of $$('video[data-stream]',$('.modal')))attachPlayer(v);break;
 case 'evidence-expand':{const row=state.events.find(x=>x.id===id);modal('现场证据',`<img src="${eventImage(row)}" style="width:100%;max-height:65vh;object-fit:contain" alt="现场证据">`,button('关闭','close'),true);break;}
 case 'report-one':await mutate(()=>api('/events/'+id+'/report',{method:'POST'}),'已加入上报队列');break;
 case 'report-all':await mutate(()=>api('/events/report-batch',{method:'POST'}),'已加入上报队列');break;
 case 'export-events':case 'export-all':{
   const link=document.createElement('a');
   link.href='/api/events/export.csv'+(a==='export-events'?'?'+new URLSearchParams(tableEventParams()):'');
   document.body.append(link);
   link.click();
   link.remove();
   break;
 }
 case 'export-stats':{
   const summary=state.eventSummary;
   csv('城管统计_'+localDay()+'.csv',['项目','数量'],[
     ['事件总数',summary.total],...Object.entries(summary.by_status),...Object.entries(summary.by_kind),
   ]);
   break;
 }
 case 'local-retry':await mutate(()=>api('/deliveries/'+id+'/retry',{method:'POST'}),'已重新排队');break;
 case 'toggle-ai':await mutate(()=>api('/config/ai',{method:'PUT',body:{...state.ai,enabled:!state.ai.enabled}}),'识别设置已更新');break;
 case 'local-ai-settings':case 'ai-parameters':aiParameterDialog();break;
 case 'reset-demo':case 'confirm-reset':toast('当前业务数据由服务器保存');break;
 case 'export-audit':csv('操作审计_'+localDay()+'.csv',['北京时间','操作人','操作内容','关联记录'],state.audit.map(a=>[a.time,a.actor,a.action,a.target]));break;
 case 'daily-report':download('城市运行日报_'+localDay()+'.md',`# 城市运行日报\n\n日期：${localDay()}\n\n${['待审核','处置中','待核查','已结案','已驳回'].map(s=>`- ${s}：${count(s)} 件`).join('\n')}\n\n设备总数：${state.devices.length} 台\n\n在线预览：${state.devices.filter(d=>d.online).length} 路\n`);break;
 case 'cloud-test':await cloudAction('test');break;
 case 'cloud-list-models':await cloudAction('models');break;
 case 'local-users':await userDialog();break;
 case 'local-toggle-user':await api('/users/'+id,{method:'PATCH',body:{active:el.dataset.active!=='true'}});await userDialog();break;
 case 'local-delete-event':{
   const event=state.events.find(item=>item.id===id);
   if(!event)throw new Error('事件不存在，请刷新列表');
   modal('删除事件',`<p>确认删除事件「${esc(event.id)}」（${esc(event.type)}）？</p>`,
     button('取消','close')+`<button type="button" class="button danger" data-action="local-confirm-delete-event" data-id="${esc(event.id)}">确认删除</button>`);
   break;
 }
 case 'local-confirm-delete-event':
   await mutate(async()=>{
     const preview=await api('/history/cleanup/preview',{method:'POST',body:{scopes:['events'],record_id:id}});
     if(preview.counts.events!==1)throw new Error('事件已不存在，请刷新列表');
     await api('/history/cleanup',{method:'POST',body:{preview_token:preview.preview_token}});
   },'事件已删除');
   break;
 case 'open-history-cleanup':showHistoryCleanup(el.dataset.scope);break;
 case 'preview-job-cleanup':{
   const preview=await api('/history/cleanup/preview',{method:'POST',body:{scopes:['detection_jobs'],record_id:id}});
   if(el.isConnected&&!$('.modal'))showHistoryPreview(preview,true);
   break;
 }
 case 'confirm-history-cleanup':
   await mutate(()=>api('/history/cleanup',{method:'POST',body:{preview_token:historyPreview.preview_token}}),'历史数据已清理');
   break;
 case 'preview-storage-item':{
   const preview=await api('/storage/items/'+encodeURIComponent(id)+'/cleanup');
   if(el.isConnected)showStorageItemPreview(preview);
   break;
 }
 case 'storage-item-page':{
   const {group,query}=storageItemPreview;
   const params=new URLSearchParams({q:query,offset:id});
   const preview=await api('/storage/items/'+encodeURIComponent(group)+'/cleanup?'+params);
   if(el.isConnected)showStorageItemPreview(preview);
   break;
 }
 case 'preview-storage-file':{
   const file=storageItemPreview.files[Number(id)];
   storageItemPreview={...storageItemPreview,preview_token:file.preview_token};
   modal('确认删除文件',`<p>${esc(file.name)}</p><p>${file.retained?'关联项目仍在使用此文件，确认后将从列表移除。':'确认删除此文件？'}</p>`,
     button('取消','close')+button('确认删除','confirm-storage-item','','danger'));
   break;
 }
 case 'confirm-storage-item':{
   const preview_token=storageItemPreview.preview_token;
   await mutate(async()=>{
     const result=await api('/storage/items/cleanup',{method:'POST',body:{preview_token}});
     storageItemPreview=null;
     const skipped=result.skipped?`，${result.skipped} 项暂时无法清理`:'';
     const retained=result.retained?`，${result.retained} 项保留给关联项目`:'';
     toast(`已移除 ${result.count} 项，释放 ${storageSize(result.bytes)}${retained}${skipped}`);
   });
   break;
 }
 case 'preview-storage-cleanup':{
   const form=$('#storage-form');
   if(!form.reportValidity())break;
   const policy=readStoragePolicy(form);
   if(Object.keys(policy).some(key=>policy[key]!==storagePolicy[key]))throw new Error('请先保存清理设置');
   showCleanupPreview(await api('/storage/cleanup'));
   break;
 }
 case 'confirm-storage-cleanup':{
   const {policy,at}=cleanupPreview;
   await mutate(async()=>{
     const result=await api('/storage/cleanup',{method:'POST',body:{policy,at}});
     cleanupPreview=null;
     const freed=result.items.recordings.bytes+result.items.backups.bytes;
     toast(`已清理 ${storageSize(freed)}${result.skipped?'，另有 '+result.skipped+' 个文件暂时无法清理':''}`);
   });
   break;
 }
 case 'add-model-mapping':{
   const list=$('#model-mappings');
   if(list.children.length>=200)throw new Error('最多可添加 200 条对应关系');
   list.insertAdjacentHTML('beforeend',modelMappingRow());
   $('input',list.lastElementChild).focus();
   break;
 }
 case 'remove-model-mapping':{
   const row=el.closest('.model-mapping-row');
   const next=row.nextElementSibling||row.previousElementSibling;
   row.remove();
   (next?$('input',next):$('[data-action="add-model-mapping"]')).focus();
   break;
 }
 case 'local-detect':if(!selected)throw new Error('请先选择设备');await api('/detection/'+selected.id+'/start',{method:'POST',body:{}});toast('识别任务已创建');await loadJobs();break;
 case 'local-stop-job':await api('/detection/'+id+'/stop',{method:'POST'});toast('正在停止任务');break;
 case 'local-password':modal('修改密码',`<form id="local-password-form"><div class="field"><label>原密码</label><input type="password" name="oldPassword" autocomplete="current-password" required></div><div class="field"><label>新密码</label><input type="password" name="password" autocomplete="new-password" minlength="10" maxlength="128" required></div><button class="button primary">保存密码</button></form>`);break;
 case 'local-logout':await api('/logout',{method:'POST'});ready=false;closeDialog();showAccess(false);loader.hidden=false;break;
 }}catch(error){toast(error.message);}})();
 },true);
 document.addEventListener('click',e=>{const el=e.target.closest('[data-action="local-edit-device"]');if(el){e.preventDefault();e.stopImmediatePropagation();deviceForm(state.devices.find(d=>d.id===el.dataset.id));}},true);
 const forms=new Set(['recording-search','event-kind-form','engine-form','cloud-model-form','local-map-form','ai-form','rule-form','settings-form','local-device-form','local-event-form','local-user-form','local-password-form','report-config-form','local-model-form','model-config-form','storage-form','history-cleanup-form','storage-item-search']);
 document.addEventListener('submit',e=>{const f=e.target;if(!ready||!forms.has(f.getAttribute('id')))return;e.preventDefault();e.stopImmediatePropagation();const fd=new FormData(f);
   if(f.id==='storage-item-search'){
     const group=storageItemPreview.group;
     api('/storage/items/'+encodeURIComponent(group)+'/cleanup?'+new URLSearchParams({q:fd.get('q')}))
       .then(preview=>{if(f.isConnected)showStorageItemPreview(preview);}).catch(error=>toast(error.message));
     return;
   }
   if(f.id==='history-cleanup-form'){
     const scopes=fd.getAll('scopes');
     if(!scopes.length){toast('请选择清理范围');return;}
     api('/history/cleanup/preview',{method:'POST',body:{before:fd.get('before')||null,scopes,record_id:fd.get('record_id')||null}})
       .then(preview=>{if(f.isConnected)showHistoryPreview(preview,Boolean(f.dataset.scope));})
       .catch(error=>toast(error.message));
     return;
   }
   if(f.id==='recording-search'){loadPlayback(f,true).catch(error=>toast(error.message));return;}mutate(async()=>{switch(f.getAttribute('id')){
 case 'event-kind-form':await api('/event-kinds',{method:'POST',body:{name:fd.get('name')}});break;
 case 'engine-form':await api('/config/ai',{method:'PUT',body:{...state.ai,engine:fd.get('engine')}});break;
 case 'cloud-model-form':await api('/config/cloud_ai',{method:'PUT',body:readCloudForm()});break;
 case 'local-device-form':{const data=Object.fromEntries([...fd].filter(([key])=>!['video','id'].includes(key)));for(const key of ['longitude','latitude'])if(data[key]==='')delete data[key];else data[key]=Number(data[key]);if(!data.source)delete data.source;const file=fd.get('video');if(file?.size){$('#device-upload-status').textContent='正在上传和校验视频…';const asset=await upload(file,'video');data.asset_id=asset.id;data.protocol='本地视频';}const id=fd.get('id');const saved=await api('/devices'+(id?'/'+id:''),{method:id?'PATCH':'POST',body:data});const section=sectionForDevice(saved);if(page==='devices'&&managementSection!==section){managementSection=section;tablePage=1;}if(page==='video'&&videoSection!==section)switchVideoSection(section);break;}
 case 'local-event-form':{const evidence=fd.get('image')?.size?await upload(fd.get('image'),'image'):null;await api('/events',{method:'POST',body:{type:fd.get('type'),district:fd.get('district'),location:fd.get('location'),device:fd.get('device'),note:fd.get('note'),evidence:evidence?.url||''}});break;}
 case 'ai-form':await api('/config/ai',{method:'PUT',body:{...state.ai,confidence:Number(fd.get('confidence')),interval:Number(fd.get('interval')),categories:fd.getAll('category')}});break;
 case 'rule-form':await api('/config/rules',{method:'PUT',body:{seconds:Number(fd.get('seconds')),meters:Number(fd.get('meters')),similarity:Number(fd.get('similarity')),enabled:fd.has('enabled')}});break;
 case 'settings-form':await api('/config/settings',{method:'PUT',body:{name:fd.get('name'),department:fd.get('department'),autoReport:fd.has('autoReport')}});break;
 case 'local-map-form':await api('/config/map',{method:'PUT',body:await UrbanMaps.formValue(fd)});break;
 case 'report-config-form':await api('/config/reporting',{method:'PUT',body:{url:fd.get('url'),token:fd.get('token'),timeout:Number(fd.get('timeout')),enabled:fd.has('enabled')}});break;
 case 'local-user-form':await api('/users',{method:'POST',body:Object.fromEntries(fd)});break;
 case 'local-password-form':await api('/password',{method:'POST',body:Object.fromEntries(fd)});break;
 case 'local-model-form':if(!fd.get('file')?.size)throw new Error('请选择模型文件');await upload(fd.get('file'),'model');break;
 case 'storage-form':await api('/storage',{method:'PUT',body:readStoragePolicy(f)});break;
 case 'model-config-form':{
   if($('#local-model-select',f).disabled)throw new Error('请等待模型列表加载');
   await api('/config/ai',{method:'PUT',body:{...state.ai,model_id:fd.get('model_id'),class_map:readModelMapping(f)}});
   break;
 }
 }},f.id==='model-config-form'?'模型配置已保存':'保存成功');},true);
 document.addEventListener('change',e=>{if(ready&&e.target.id==='case-priority'){e.stopImmediatePropagation();}},true);
 async function initialize(){try{const health=await api('/health');if(health.setupRequired){showAccess(true);return;}try{actor=await api('/session');await refresh();loader.hidden=true;}catch{showAccess(false);}}catch{loader.textContent='业务服务暂不可用，请检查服务运行状态';}}
 setInterval(()=>{if(ready&&!document.hidden)loadReceiver();},5000);
 let locationPolling=false;
 setInterval(async()=>{
   if(!ready||page!=='map'||document.hidden||locationPolling||!disposeMap)return;
   locationPolling=true;
   const currentMap=disposeMap;
   try{
     const devices=await api('/devices');
     if(!ready||page!=='map'||disposeMap!==currentMap)return;
     state.devices=devices;
     syncCameras();
     currentMap.update(devices,state.events);
     const rows=$('#device-location-rows');
     if(rows)rows.innerHTML=deviceLocationRows();
   }catch{}
   finally{locationPolling=false;}
 },5000);
 setInterval(pollWorkspace,12000);
 initialize();
})();
}
