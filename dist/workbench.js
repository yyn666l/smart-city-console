'use strict';
// V2 presentation layer. Reuses the local event lifecycle and persistence from app.js.
const moduleLinks=[['overview','综合工作台','overview'],['video','智能感知','video'],['events','事件中心','events'],['chart','分析研判','chart'],['settings','系统管理','settings']];
const workNav=[['overview','综合工作台','overview'],['video','视频智能巡查','video'],['map','城市感知地图','map'],['events','事件台账','events'],['review','事件审核处置','review'],['dedup','重复事件管理','dedup'],['upload','事件上报管理','upload'],['devices','采集设备管理','devices'],['search','历史数据检索','search'],['chart','统计分析','chart'],['report','运行报告','report']];
let screenLayout=4, cameraGroup='all', resourceQuery='', reviewSelected=null, reviewQuery='', queueStatus='待审核', evidenceView='现场抓拍', activeCameraIndex=0;
const collapsedGroups=new Set(), openResourceCities=new Set();
const reviewDrafts=new Map();
const reviewPageSize=20;
let reviewPage=1, reviewTarget='', reviewDetailUpdated=null;
const cameraViews=[
 {id:'SB-018',name:'老街 · 东口',area:'屯溪区',image:'street.jpg',type:'垃圾堆放',box:[36,55,21,35]},
 {id:'SB-021',name:'步行街 · 东口',area:'屯溪区',image:'junction.jpg',type:'非机动车违停',box:[64,47,25,39]},
 {id:'SB-036',name:'城区主干道 · 路口',area:'黄山区',image:'boulevard.jpg',type:null},
 {id:'SB-042',name:'城区道路 · 巡查车前视',area:'黄山区',image:'avenue.jpg',type:null},
 {id:'SB-056',name:'城区道路 · 路段巡查',area:'徽州区',image:'vehicle.jpg',type:null},
 {id:'SB-062',name:'商业街 · 东口',area:'歙县',image:'junction.jpg',type:'非机动车违停',box:[60,46,26,42]},
 {id:'SB-073',name:'城区道路 · 路口',area:'休宁县',image:'boulevard.jpg',type:null},
 {id:'SB-089',name:'城区主干道 · 东侧',area:'黟县',image:'avenue.jpg',type:null},
 {id:'SB-103',name:'市场入口 · 车载右视',area:'祁门县',image:'vehicle.jpg',type:null}
];
const mediaFor=e=>e.type==='垃圾堆放'?'waste.jpg':e.type==='占道经营'?'junction.jpg':e.type==='非机动车违停'?'street.jpg':'boulevard.jpg';
const activeModule=()=>['video','map','devices'].includes(page)?'video':['events','review','dedup','upload','search'].includes(page)?'events':['chart','report'].includes(page)?'chart':page==='settings'?'settings':'overview';
function workChrome(){const label=workNav.find(n=>n[0]===page)?.[1]||'系统设置';return `<header class="productbar"><a class="product-brand" href="#overview"><span class="product-logo">${icon('city')}</span><strong>智慧城管平台</strong></a><nav class="primary-nav" aria-label="业务模块">${moduleLinks.map(([id,l,i])=>`<a href="#${id}" class="${activeModule()===id?'active':''}">${icon(i)}${l}</a>`).join('')}</nav><div class="product-user"><span class="demo-badge">演示环境</span><button class="plain" data-action="notifications" aria-label="待办通知">${icon('bell')}</button><span class="avatar">管</span><span>系统管理员</span><button class="icon-button mobile-menu" data-action="menu" aria-label="展开导航" aria-controls="work-navigation" aria-expanded="false">${icon('menu')}</button></div></header><aside class="sidebar" id="work-navigation" aria-label="主导航"><span class="nav-selection" aria-hidden="true" hidden></span><div class="nav-caption">业务应用</div><nav class="nav-list">${workNav.map(([id,l,i],n)=>`${n===7?'<div class="nav-caption" style="padding:16px 13px 7px">运行管理</div>':''}<a class="nav-item ${page===id?'active':''}" href="#${id}" ${page===id?'aria-current="page"':''}>${icon(i)}<span>${l}</span>${id==='review'?`<span class="nav-count">${count('待审核')}</span>`:''}</a>`).join('')}</nav><div class="sidebar-bottom"><a href="#settings" class="nav-item ${page==='settings'?'active':''}">${icon('settings')}系统设置</a><div class="env-status"><span>智慧城管平台</span><span style="margin-left:auto;color:#a7b4c5">v2.0</span></div></div></aside><div class="workspace"><div class="topbar"><div class="breadcrumb">${icon('overview')} <a href="#overview">首页</a><span>/</span><span data-current-module>${moduleLinks.find(m=>m[0]===activeModule())[1]}</span><span>/</span><b data-current-page>${label}</b></div><div class="top-right"><time id="clock" class="clock"></time></div></div><main class="main" id="main"></main></div>`;}
const reduceWorkMotion=matchMedia('(prefers-reduced-motion: reduce)');
function positionNavSelection(sidebar, animate=false){
  const indicator=sidebar.querySelector('.nav-selection');
  const link=sidebar.querySelector('.nav-item[aria-current="page"]');
  const list=sidebar.querySelector('.nav-list');
  const row=link?.getBoundingClientRect();
  const viewport=link&&list.contains(link)?list.getBoundingClientRect():sidebar.getBoundingClientRect();
  const center=row ? row.top+row.height/2 : 0;
  const visible=row&&center-10>=viewport.top&&center+10<=viewport.bottom;
  const previousCenter=indicator.hidden?null:indicator.getBoundingClientRect().top+10;
  indicator.hidden=!visible;
  const target=visible?center-sidebar.getBoundingClientRect().top:null;
  const top=visible?String(target-10)+'px':'';

  if(animate&&indicator.dataset.page===page&&indicator.style.top===top)return;
  for(const animation of indicator.getAnimations())animation.cancel();
  indicator.style.top=top;
  indicator.dataset.page=page;
  if(animate&&visible&&previousCenter!==null&&Math.abs(previousCenter-center)>1&&!reduceWorkMotion.matches){
    indicator.animate([{transform:'translateY('+String(previousCenter-center)+'px)'},{transform:'translateY(0)'}],
      {duration:220,easing:'cubic-bezier(.22,.68,.25,1)'});
  }
}
window.addEventListener('resize',()=>{
  const sidebar=$('#work-navigation');
  if(sidebar)positionNavSelection(sidebar);
});
function updateWorkNavigation(){
  const module=moduleLinks.find(item=>item[0]===activeModule());
  $('[data-current-module]').textContent=module[1];
  $('[data-current-page]').textContent=workNav.find(item=>item[0]===page)?.[1]||'系统设置';
  for(const link of $$('.primary-nav a'))link.classList.toggle('active',link.hash==='#'+module[0]);
  for(const link of $$('.sidebar a.nav-item')){
    const active=link.hash==='#'+page;
    link.classList.toggle('active',active);
    if(active)link.setAttribute('aria-current','page');
    else link.removeAttribute('aria-current');
  }
  const sidebar=$('#work-navigation');
  const pending=sidebar.querySelector('.nav-count');
  if(pending)pending.textContent=count('待审核');
  positionNavSelection(sidebar,true);
}
function animateWorkPage(main, header){
  if(reduceWorkMotion.matches||main.firstElementChild!==header)return;
  const easing='cubic-bezier(.22,.68,.25,1)';
  header.animate([{opacity:.84,transform:'translateY(4px)'},{opacity:1,transform:'translateY(0)'}],
    {duration:160,easing});
  for(const body of main.children){
    if(body===header||body.matches('.page-footer'))continue;
    body.animate([{opacity:.84},{opacity:1}],{duration:180,easing});
  }
}
function render(view=page){
  const screens={overview:workOverview,video:workVideo,map:mapPage,events:eventsPage,review:workReview,search:eventsPage,devices:devicesPage,dedup:dedupPage,upload:uploadPage,chart:chartPage,report:reportPage,settings:settingsPage};
  if(!$('.productbar')){
    $('#app').innerHTML=workChrome();
    const sidebar=$('#work-navigation');
    sidebar.querySelector('.nav-list').addEventListener('scroll',()=>positionNavSelection(sidebar),{passive:true});
  }
  const main=$('#main');
  const switching=main.dataset.view!==undefined&&main.dataset.view!==view;
  main.dataset.view=view;
  main.dataset.page=page;
  updateWorkNavigation();
  main.innerHTML=screens[page]()+`<footer class="page-footer"><span>智慧城管平台</span><span>城市智能感知与事件处置</span></footer>`;
  updateClock();
  recolorCharts();
  restoreReviewDepartment();
  const header=main.firstElementChild;
  if(switching&&header)queueMicrotask(()=>animateWorkPage(main,header));
}
function restoreReviewDepartment(){const saved=reviewDrafts.get(reviewSelected)?.department;if(page==='review'&&saved&&$('#dispatch-dept'))$('#dispatch-dept').value=saved;}
function recolorCharts(){for(const el of $$('.trend-chart path[stroke="#43cbbb"]'))el.setAttribute('stroke','#4088ed');for(const el of $$('.trend-chart path[stroke="#598eea"]'))el.setAttribute('stroke','#62bca4');for(const el of $$('.donut circle[stroke="#233449"]'))el.setAttribute('stroke','#eef2f8');}
function workStats(){const online=state.devices.filter(d=>d.online).length;return stats([['今日发现事件',state.events.length,'件','<b>AI 智能发现</b> 固定点位与车载采集','events'],['待人工审核',count('待审核'),'件',`其中 <b style="color:#db9a44">${state.events.filter(e=>e.status==='待审核'&&e.priority==='高').length} 件</b> 为高优先级事件`,'review'],['处置任务',count('处置中')+count('待核查'),'件',`处置中 ${count('处置中')} · 待核查 ${count('待核查')}`,'check'],['设备在线',online,`/ ${state.devices.length} 台`,`在线率 <b>${(online/Math.max(1,state.devices.length)*100).toFixed(1)}%</b> · ${state.devices.length-online} 台离线`,'devices']]);}
function layoutButtons(){return `<div class="panel-segments" aria-label="监控分屏">${[1,4,9].map(n=>`<button class="segment ${screenLayout===n?'active':''}" data-action="wall-layout" data-size="${n}" aria-label="${n}分屏" aria-pressed="${screenLayout===n}">${n===1?'单屏':n+' 分屏'}</button>`).join('')}</div>`;}
function cameraWall(home=false){const cameras=cameraViews.filter(camera=>cameraGroup==='all'||camera.area===cameraGroup);const selected=cameraViews[activeCameraIndex];const active=cameras.includes(selected)?selected:cameras[0];const views=(active?[active,...cameras.filter(camera=>camera!==active)]:[]).slice(0,screenLayout);while(views.length<screenLayout)views.push(null);return `<div class="camera-wall layout-${screenLayout}" id="camera-wall">${views.map((c,i)=>{if(!c)return `<div class="monitor-feed offline-feed">${icon('video')}<small>空闲窗口</small><button class="text-button" data-action="clear-camera-filter">显示全部点位</button></div>`;const confidence=c.type==='垃圾堆放'?.92:.96;const show=c.type&&boxes&&state.ai.enabled&&state.ai.categories.includes(c.type)&&state.ai.confidence<=confidence;return `<div class="monitor-feed ${i===0?'active':''}" role="button" tabindex="0" data-action="select-feed" data-index="${cameraViews.findIndex(v=>v.id===c.id)}" aria-label="选择${esc(c.name)}监控画面"><img src="./assets/${c.image}" alt="${esc(c.name)}监控画面"><div class="feed-label"><span><i class="dot"></i>${esc(c.name)}</span><span>${icon('expand')}</span></div>${show?`<div class="bbox ${c.type==='非机动车违停'?'green':''}" style="left:${c.box[0]}%;top:${c.box[1]}%;width:${c.box[2]}%;height:${c.box[3]}%"><span>${c.type} ${Math.round(confidence*100)}%</span></div>`:''}<span class="feed-time mono">${c.id} · ${paused?'已暂停':'2026-10-28 14:36:12'}</span><span class="feed-number">${i+1<10?'0':''}${i+1}</span></div>`;}).join('')}</div>`;}
function videoTools(){return `<div class="wall-tools">${button(paused?'恢复预览':'暂停预览','pause',paused?'play':'pause','small')}${button(boxes?'隐藏标注':'显示标注','boxes','expand','small')}${button('画面抓拍','capture-selected','camera','small')}${button('放大画面','enlarge-selected','expand','small')}</div>`;}
function queuePanel(limit=4){const rows=(state.eventList?.queue||state.events.filter(e=>queueStatus==='全部'||e.status===queueStatus)).slice(0,limit);return `<aside class="panel alert-queue">${panelHead('智能发现 · 待办事件',`<span class="queue-count">待审核 <b>${count('待审核')}</b></span>`)}<div class="queue-filters">${['待审核','处置中','全部'].map(s=>`<button class="${queueStatus===s?'active':''}" data-action="queue-filter" data-status="${s}">${s}</button>`).join('')}</div><div class="queue-list">${rows.map(e=>`<div class="queue-item" role="button" tabindex="0" data-action="open-review" data-id="${e.id}"><div class="queue-photo"><img src="${eventImage(e)}" alt="${e.type}事件抓拍"></div><div class="queue-data"><div class="title">${e.type}${tag(e.priority==='高'?'优先':e.source==='人工登记'?'人工上报':'AI 发现',e.priority==='高'?'red':'blue')}</div><div class="address">${e.location}</div><div class="meta"><span class="mono">${[e.time.slice(0,5),e.device].filter(Boolean).map(esc).join(' · ')}</span>${tag(e.status)}</div></div></div>`).join('')||'<div class="empty">暂无该状态事件</div>'}</div><div class="queue-actions"><a href="#review">前往事件审核工作台 →</a></div></aside>`;}
function overviewMetrics(){
  const date=state.today||'2026-10-28';
  return `<div class="overview-metrics">
    <div class="overview-section-heading"><h1>综合工作台</h1><div class="overview-section-actions">
      <time datetime="${date}">${date}</time>${button('刷新','refresh','refresh','small')}
    </div></div>
    ${workStats()}
  </div>`;
}
function overviewDeviceSummary(){return `<section class="panel overview-device-summary">${panelHead('设备运行概况','<a class="text-button" style="font-size:11px" href="#devices">设备台账 →</a>')}<div class="security-list"><div><span>固定摄像头</span><b>${state.devices.filter(d=>d.type==='固定摄像头').length} 台</b></div><div><span>车载采集终端</span><b>${state.devices.filter(d=>d.type==='车载采集').length} 台</b></div><div><span>离线设备</span><b style="color:#d99748">${state.devices.filter(d=>!d.online).length} 台</b></div></div></section>`;}
function workOverview(){return overviewMetrics()+`<div class="overview-workspace"><div><section class="panel monitor-panel">${panelHead('视频智能巡查',`<div style="display:flex;align-items:center;gap:13px">${layoutButtons()}<a class="text-button" href="#video" style="font-size:11px">巡查工作台 →</a></div>`)}${cameraWall(true)}${videoTools()}<div class="mini-summary"><span>接入点位 <b>${state.devices.length}</b></span><span>检测场景 <b>${state.ai.categories.length}</b></span><span>置信度阈值 <b>${Number(state.ai.confidence).toFixed(2)}</b></span><span>检测间隔 <b>${state.ai.interval} 秒</b></span></div></section><div class="overview-bottom"><section class="panel">${panelHead('事件发现趋势','<small>近 7 日</small>')}${trendChart()}</section><section class="panel">${panelHead('业务快捷入口','<small>常用操作</small>')}<div class="quick-actions">${[['review','review','事件审核'],['devices','devices','设备管理'],['dedup','dedup','重复事件'],['report','report','运行报告']].map(([id,i,l])=>`<a href="#${id}" class="quick-action">${icon(i)}${l}</a>`).join('')}</div><div class="duty-card"><span>今日已结案 <b><span data-overview-closed>${state.eventSummary?.trend.at(-1)?.closed??count('已结案')}</span> 件</b></span><span>待核查 <b><span data-overview-review>${count('待核查')}</span> 件</b></span><a href="#chart" class="text-button" style="font-size:10px">统计分析 →</a></div><div class="duty-card"><span>最新操作</span><b>${state.audit.length?esc(state.audit[0].action):'暂无操作记录'}</b></div></section></div></div><div>${overviewDeviceSummary()}${queuePanel(5)}</div></div>`;}
function resourceTree(){return `<aside class="panel resource-panel" id="resource-panel">${panelHead('视频资源目录',`<button class="plain" data-action="expand-resources" aria-label="展开设备目录">${icon('down')}</button>`)}<div class="resource-search"><input type="search" id="resource-search" placeholder="搜索点位名称 / 编号" aria-label="搜索视频点位" value="${esc(resourceQuery)}"></div><div id="resource-tree">${resourceTreeContent()}</div></aside>`;}
function resourceTreeContent(cameras=cameraViews,cameraName=camera=>`${camera.name.split(' · ')[0]} ${camera.id.slice(3)}`){
  const matches=cameras.filter(camera=>!resourceQuery||[camera.name,camera.id,cameraName(camera)].some(value=>value.includes(resourceQuery)));
  const groups=Object.entries(state.settings.districts_by_city||districtsByCity);
  const selected=cameraViews[activeCameraIndex];
  const cameraButtons=rows=>rows.map(camera=>
    `<button type="button" class="tree-camera ${selected===camera?'active':''}" data-action="tree-camera" data-index="${cameraViews.indexOf(camera)}">${icon('camera')}<span>${esc(cameraName(camera))}</span></button>`
  ).join('');
  const assigned=new Set(groups.flatMap(([,areas])=>areas));
  const unassigned=matches.filter(camera=>!assigned.has(camera.area));
  const unassignedRows=unassigned.length?`<div role="group" aria-label="未分配区县">
    <div class="tree-group">未分配区县<small>${unassigned.length} 路</small></div>${cameraButtons(unassigned)}
  </div>`:'';
  const cities=groups.map(([city,areas])=>{
    const cityCameras=matches.filter(camera=>areas.includes(camera.area));
    const expanded=resourceQuery?cityCameras.length>0:openResourceCities.has(city);
    const districts=areas.map(area=>{
      const districtCameras=cityCameras.filter(camera=>camera.area===area);
      const districtOpen=!collapsedGroups.has(area);
      const rows=districtOpen?cameraButtons(districtCameras):'';
      return `<button type="button" class="tree-group" data-action="tree-group" data-area="${esc(area)}" aria-expanded="${districtOpen}">${icon(districtOpen?'down':'right')}${esc(area)}<small>${districtCameras.length} 路</small></button>${rows}`;
    }).join('');
    return `<details class="resource-city" data-city="${esc(city)}" ${expanded?'open':''}>
      <summary class="tree-group">${icon('right')}${esc(city)}<small>${cityCameras.length} 路</small></summary>
      <div class="resource-city-districts">${districts}</div>
    </details>`;
  }).join('');
  return `<div class="tree"><button type="button" class="tree-group" data-action="all-cameras">${icon('map')}全部视频资源<small>${cameras.length} 路</small></button>${cities}${unassignedRows}</div>`;
}
document.addEventListener('toggle',e=>{
  const group=e.target;
  if(resourceQuery||!group.isConnected||!group.matches('details.resource-city'))return;
  if(group.open)openResourceCities.add(group.dataset.city);
  else openResourceCities.delete(group.dataset.city);
},true);
function workVideo(){const active=cameraViews[activeCameraIndex];return pageHeader('视频智能巡查','按区域选择点位，联动查看监控画面、识别结果和抓拍记录。',button('识别参数','ai-parameters','settings')+button('人工登记事件','manual-event','plus','primary'))+`<div class="workspace-toolbar"><span class="status-line"><i class="dot"></i>资源目录 9 路 · 当前 ${cameraGroup==='all'?'全部区域':cameraGroup}</span><span class="spacer"></span>${button('清除区域筛选','clear-camera-filter','refresh','small')}</div><div class="surveillance">${resourceTree()}<div><section class="panel monitor-panel">${panelHead('视频预览',layoutButtons())}${cameraWall()}${videoTools()}<div class="algorithm-bar"><i class="dot"></i><span>当前点位 <b>${cameraGroup==='all'||active.area===cameraGroup?active.id:'—'}</b></span><span>检测间隔 <b>${state.ai.interval}s</b></span><button class="text-button" data-action="ai-parameters">配置算法 →</button></div></section><section class="panel recognition-info">${panelHead('事件抓拍记录','<a class="text-button" href="#events" style="font-size:10px">全部记录 →</a>')}<div class="capture-strip">${state.events.slice(0,4).map(e=>`<div class="capture-item" role="button" tabindex="0" data-action="open-review" data-id="${e.id}"><img src="${eventImage(e)}" alt="${e.type}事件抓拍"><div><span>${e.type}</span><span>${e.confidence}%</span></div><small class="mono">${e.time} · ${e.device}</small></div>`).join('')}</div></section><section class="panel event-records">${panelHead('最近识别记录','')}<div class="table-wrap"><table><thead><tr><th>发现时间</th><th>采集点位</th><th>事件类型</th><th>置信度</th><th>状态</th></tr></thead><tbody>${state.events.slice(0,4).map(e=>`<tr><td class="mono">${e.time}</td><td class="mono">${e.device}</td><td>${e.type}</td><td>${e.confidence}%</td><td>${tag(e.status)}</td></tr>`).join('')}</tbody></table></div></section></div>${queuePanel(5)}</div>`;}
function aiParameterDialog(){modal('识别任务参数',`<form id="ai-form"><div class="video-parameter-grid"><div><div class="field"><label class="range-label">置信度阈值 <b id="confidence-label">${Number(state.ai.confidence).toFixed(2)}</b></label><input name="confidence" id="confidence-range" aria-label="置信度阈值" type="range" min="0.5" max="0.99" step="0.01" value="${state.ai.confidence}"><small>低于阈值的识别结果不展示</small></div><div class="field"><label for="interval">检测间隔</label><select name="interval" id="interval">${[1,2,3,5,10].map(n=>`<option value="${n}" ${state.ai.interval===n?'selected':''}>${n} 秒</option>`).join('')}</select></div></div><div><div class="field"><label>识别场景</label>${types.map(t=>`<label class="check-row"><input type="checkbox" name="category" value="${t}" ${state.ai.categories.includes(t)?'checked':''}>${t}</label>`).join('')}</div></div></div><button class="button primary" type="submit" style="margin-top:15px">保存识别参数</button></form>`);}
function workReview(){const statuses=['待审核','处置中','待核查','已结案','已驳回'];return pageHeader('事件审核处置','核实问题、确认分类、派发责任部门，跟踪处置进展。',button('事件台账','go-events','events')+button('导出事件','export-all','download'))+`<div class="review-summary">${[['待审核','待审核事件','review'],['处置中','正在处置','events'],['待核查','待核查反馈','pin'],['已结案','已结案归档','check']].map(([s,l,i])=>`<div class="review-kpi"><div><label>${l}</label><b class="mono">${count(s)}<small>件</small></b></div>${icon(i)}</div>`).join('')}</div><div class="review-layout"><section class="panel review-list-panel"><div class="tabbar">${statuses.map(s=>`<button class="${reviewTab===s?'active':''}" data-action="review-tab" data-id="${s}">${s}<em>${count(s)}</em></button>`).join('')}</div><div class="review-search"><input id="review-search" type="search" placeholder="搜索事件类型、编号或地点" aria-label="搜索审核事件" value="${esc(reviewQuery)}"></div><div id="review-items">${reviewList()}</div></section><div id="review-detail">${reviewDetail()}</div></div>`;}
function reviewRows(){return state.eventList?.items||state.events.filter(e=>e.status===reviewTab&&(!reviewQuery||[e.type,e.id,e.location].some(v=>v.includes(reviewQuery))));}
function visibleReviewRows(rows){
  if(state.eventList)return rows;
  reviewPage=Math.min(reviewPage,Math.max(1,Math.ceil(rows.length/reviewPageSize)));
  const offset=(reviewPage-1)*reviewPageSize;
  return rows.slice(offset,offset+reviewPageSize);
}
function selectReviewRecord(rows=visibleReviewRows(reviewRows())){
  const selected=rows.find(event=>event.id===reviewSelected)||rows[0];
  reviewSelected=selected?.id||null;
  return selected;
}
function reviewList(){
  const rows=reviewRows();
  const visibleRows=visibleReviewRows(rows);
  const total=state.eventList?.total??rows.length;
  const pages=Math.ceil(total/reviewPageSize);
  selectReviewRecord(visibleRows);
  const controls=pages>1?`<div class="pagination review-pagination">
    <span>共 ${total} 条 · ${reviewPage} / ${pages} 页</span>
    <div>
      <button type="button" class="button small" data-action="review-prev" aria-label="上一页审核事件" ${reviewPage<=1?'disabled':''}>${icon('left')}</button>
      <button type="button" class="button small" data-action="review-next" aria-label="下一页审核事件" ${reviewPage>=pages?'disabled':''}>${icon('right')}</button>
    </div>
  </div>`:'';
  return `<div class="review-list">${visibleRows.map(event=>`<div class="review-list-item ${reviewSelected===event.id?'active':''}" role="button" tabindex="0" data-action="review-select" data-id="${esc(event.id)}">
    <img src="${esc(eventImage(event))}" alt="事件证据缩略图" loading="lazy">
    <div><strong><span class="review-event-type">${esc(event.type)}</span>${event.priority==='高'?tag('优先','red'):tag(event.status)}</strong>
    <p>${esc(event.location)}</p><small class="mono">${esc(event.id.slice(-4))} · ${[event.time.slice(0,5),event.device].filter(Boolean).map(esc).join(' · ')}</small></div>
  </div>`).join('')||'<div class="review-list-empty">暂无匹配的事件</div>'}</div>${controls}`;
}
function redrawReview(){
  $('#review-items').innerHTML=reviewList();
  $('#review-detail').innerHTML=reviewDetail();
  restoreReviewDepartment();
  reviewDetailUpdated?.();
}
function reviewDetail(){const e=selectReviewRecord();if(!e)return `<section class="panel"><div class="empty">当前队列暂无事件。可切换状态查看其他任务。</div></section>`;const stages=['AI 发现','人工审核','派遣处置','现场核查','结案归档'];const step={'待审核':0,'已驳回':0,'处置中':2,'待核查':3,'已结案':4}[e.status];const canProcess=['待审核','处置中','待核查'].includes(e.status);const actions=e.status==='待审核'?`<button class="button" data-action="transition" data-id="${e.id}" data-status="已驳回">驳回事件</button><button class="button primary" data-action="transition" data-id="${e.id}" data-status="处置中">${icon('check')}审核通过并派单</button>`:e.status==='处置中'?`<button class="button primary" data-action="transition" data-id="${e.id}" data-status="待核查">提交处置反馈</button>`:e.status==='待核查'?`<button class="button" data-action="transition" data-id="${e.id}" data-status="处置中">退回重新处置</button><button class="button primary" data-action="transition" data-id="${e.id}" data-status="已结案">核查通过 · 结案</button>`:`<button class="button" data-action="detail" data-id="${e.id}">查看归档详情</button>`;
return `<section class="panel review-detail">${panelHead(`<span class="case-heading">${esc(e.type)}<span class="case-number mono">${esc(e.id)}</span></span>`,tag(e.status))}<div class="case-main"><div class="case-stages">${stages.map((s,i)=>`<span class="${i<=step?'done':''}"><i>${i+1}</i>${s}</span>${i<4?'<span class="stage-arrow">—</span>':''}`).join('')}</div><div class="case-body"><div class="case-evidence"><figure><img src="${window.URBAN_LOCAL?eventImage(e):'./assets/'+(evidenceView==='关联点位'?'street.jpg':mediaFor(e))}" alt="${e.type}事件抓拍">${window.URBAN_LOCAL?'':`<div class="bbox"><span>${e.type} ${e.confidence}%</span></div>`}<figcaption>${evidenceView} · ${e.device} · ${e.date||'2026-10-28'} ${e.time}<button class="plain" style="float:right;color:white;padding:0" data-action="evidence-expand" data-id="${e.id}" aria-label="放大证据">${icon('expand')}</button></figcaption></figure><div class="evidence-views">${['现场抓拍','识别目标','关联点位'].map((s,i)=>`<button class="${evidenceView===s?'active':''}" data-action="evidence-view" data-view="${s}"><img src="${window.URBAN_LOCAL?eventImage(e):'./assets/'+(i===2?'street.jpg':mediaFor(e))}" alt="${s}抓拍素材" style="${i===1?'object-position:60% 70%;transform:scale(1.05)':''}"><span>${s}</span></button>`).join('')}</div></div><div><dl class="case-fields">${[['事件编号',e.id],['发现时间',(e.date||'2026-10-28')+' '+e.time],['发生地点',e.location],['所属区域',e.district],['问题分类','市容环境 / '+e.type],['采集设备',e.device],['发现来源',e.source||'AI 智能识别'],['AI 置信度',(e.source==='人工登记'?'不适用':e.confidence+'%')],['责任部门',e.department||'待分派']].map(([k,v])=>`<div><dt>${k}</dt><dd>${esc(v)}</dd></div>`).join('')}</dl><div class="case-map light-map">${mapSVG()}<span class="map-pin">${icon('pin')}</span></div></div></div><div class="case-form"><h3>${e.status==='待审核'?'审核与派单':e.status==='处置中'?'处置结果反馈':e.status==='待核查'?'核查结果确认':'归档信息'}<small>操作人：管理员</small></h3>${e.status==='待审核'?`<div class="case-form-grid"><div class="field"><label for="dispatch-dept">责任部门</label><select id="dispatch-dept"><option>市容环境管理中心</option><option>属地街道办事处</option><option>城市管理综合执法大队</option><option>环境卫生管理处</option></select></div><div class="field"><label for="case-priority">事件优先级</label><select id="case-priority"><option value="普通" ${e.priority==='普通'?'selected':''}>普通</option><option value="高" ${e.priority==='高'?'selected':''}>高优先级</option></select></div></div>`:''}<div class="field" style="margin-bottom:0"><label for="event-note">${e.status==='待审核'?'审核意见（驳回时必填）':e.status==='处置中'?'处置反馈（必填）':e.status==='待核查'?'核查说明':'处理说明'}</label><textarea id="event-note" rows="2" maxlength="500" ${!canProcess?'readonly':''} placeholder="${e.status==='待审核'?'请核实现场情况，确认事件类型和责任部门…':'填写本次处理结果或核查说明…'}">${canProcess?esc(reviewDrafts.get(e.id)?.note||''):esc(e.note)}</textarea></div></div>${e.history.length?`<details class="case-history"><summary>${icon('clock')}流转记录（${e.history.length}）</summary><ul>${e.history.map(h=>`<li><b>${esc(h.action)}</b>${esc(h.time)}<br>${esc(h.note||'无补充说明')}</li>`).join('')}</ul></details>`:''}</div><div class="case-footer"><span></span><div>${actions}</div></div></section>`;}
function deviceActions(device){
  const id=esc(device.id);
  const details=`<button type="button" class="text-button" data-action="device-detail" data-id="${id}">设备详情</button>`;
  if(!window.URBAN_LOCAL||state.user?.role!=='admin')return details;
  return `${details} <button type="button" class="button small danger" data-action="local-delete-device" data-id="${id}">删除</button>`;
}
function deviceList(devices=state.devices){const all=devices.filter(d=>(!query||[d.name,d.id,d.location,d.vehicle_no,d.camera_view].some(value=>String(value||'').includes(query)))&&(!statusFilter||(statusFilter==='在线')===d.online));const pager=pagination(all.length,9);return `<div class="table-wrap"><table><thead><tr><th>设备编号</th><th>设备名称 / 安装位置</th><th>所属区域</th><th>设备类型</th><th>接入协议</th><th>在线状态</th><th>操作</th></tr></thead><tbody>${all.slice((tablePage-1)*9,tablePage*9).map(d=>`<tr><td class="mono">${d.id}</td><td><span style="color:#566f90">${esc(d.name)}</span><small style="display:block;color:#a3b3c7;font-size:10px;margin-top:7px">${esc([d.vehicle_no,d.camera_view,d.location].filter(Boolean).join(' · '))}</small></td><td>${esc(d.district)}</td><td>${esc(d.type)}</td><td class="mono">${d.protocol}</td><td>${tag(d.online?'在线':'离线')}</td><td>${deviceActions(d)}</td></tr>`).join('')||'<tr><td colspan="7" class="empty">没有匹配的设备</td></tr>'}</tbody></table></div>${pager}`;}
function mapSVG(){let blocks='';for(let y=0;y<9;y++)for(let x=0;x<15;x++){if((x+y)%5)blocks+=`<rect x="${x*60+8}" y="${y*48+8}" width="${38+x%3*3}" height="${29+y%2*3}" rx="2" fill="${(x+y)%7===0?'#d1e2d6':'#e0e7e7'}"/>`;}
return `<svg class="city-map light-map" viewBox="0 0 900 420" preserveAspectRatio="xMidYMid slice" aria-label="城区位置示意图，非真实地图"><rect width="900" height="420" fill="#edf1f0"/>${blocks}<path class="map-river" d="M710-40C600 75 775 100 684 190S614 310 690 460" fill="none" stroke="#c2dfe9" stroke-width="56"/><g fill="#cfe1d3"><path d="M50 95h130v77H80zM420 30h85l20 65h-88zM340 300h120v70H320z"/></g><g fill="none" stroke="#fff" stroke-width="7"><path d="M-20 80L900 125M-20 200L920 250M-20 330L920 363M135-30L210 450M310-30L350 450M510-30L476 450M810-30L760 450M-10 410L910 10M-40 10L820 430"/></g><path d="M-20 290C180 230 360 300 520 240S740 125 930 175M405-40C465 100 355 180 410 280S515 370 540 460" fill="none" stroke="#fefefe" stroke-width="13"/><path d="M-20 290C180 230 360 300 520 240S740 125 930 175M405-40C465 100 355 180 410 280S515 370 540 460" fill="none" stroke="#e8d9b5" stroke-width="3"/><g fill="#9aadb9" font-size="12"><text x="205" y="108">屯溪区</text><text x="510" y="320">黄山区</text><text x="110" y="290">徽州区</text><text x="745" y="80">歙县</text><text x="427" y="182" fill="#7d95a4" font-size="16">黄 山</text><text x="287" y="211" font-size="10">长江中路</text><text x="560" y="233" font-size="10">芜湖路</text><text x="660" y="365" font-size="10" fill="#8aafbf">南淝河</text></g></svg>`;}
function manualEvent(){modal('人工登记城市管理事件',`<form id="manual-event-form"><div class="form-grid"><div class="field"><label for="manual-type">事件类型</label><select name="type" id="manual-type">${types.map(t=>`<option>${t}</option>`).join('')}</select></div><div class="field"><label for="manual-district">所属区域</label><select name="district" id="manual-district">${districts.map(d=>`<option>${d}</option>`).join('')}</select></div></div><div class="field"><label for="manual-location">发生位置</label><input id="manual-location" name="location" maxlength="80" required value="${esc(cameraViews[activeCameraIndex].name.replace(' · ','与'))}"></div><div class="field"><label for="manual-note">问题描述</label><textarea name="note" id="manual-note" maxlength="500" required rows="3" placeholder="描述现场发现的问题…"></textarea></div><button class="button primary" type="submit" style="margin-top:14px">登记并进入待审队列</button></form>`);}
document.addEventListener('input',e=>{if(e.target.id==='event-note'&&page==='review'&&reviewSelected){reviewDrafts.set(reviewSelected,{...reviewDrafts.get(reviewSelected),note:e.target.value});}if(e.target.id==='resource-search'){resourceQuery=e.target.value.trim();$('#resource-tree').innerHTML=resourceTreeContent();}if(e.target.id==='review-search'){reviewQuery=e.target.value.trim();reviewPage=1;reviewTarget='';if(reloadEventView)reloadEventView('review',true);else redrawReview();}});
document.addEventListener('click',e=>{const el=e.target.closest('[data-action]');if(!el||el.disabled)return;const a=el.dataset.action;
switch(a){
case 'wall-layout':screenLayout=Number(el.dataset.size);render();break;
case 'select-feed':activeCameraIndex=Number(el.dataset.index);selectedCamera=cameraViews[activeCameraIndex].id;render();break;
case 'tree-camera':{
  activeCameraIndex=Number(el.dataset.index);
  const camera=cameraViews[activeCameraIndex];
  selectedCamera=camera.id;
  if(cameraGroup!=='all')cameraGroup=camera.area;
  render();
  break;
}
case 'tree-group':{
  const area=el.dataset.area;
  const index=cameraViews.findIndex(camera=>camera.area===area);
  if(index!==-1)activeCameraIndex=index;
  collapsedGroups.has(area)?collapsedGroups.delete(area):collapsedGroups.add(area);
  cameraGroup=area;
  render();
  break;
}
case 'all-cameras':case 'clear-camera-filter':cameraGroup='all';render();break;
case 'expand-resources':$('#resource-panel').classList.toggle('expanded');break;
case 'queue-filter':queueStatus=el.dataset.status;render();break;
case 'open-review':{
  const record=state.events.find(r=>r.id===el.dataset.id);
  if(!record)break;
  reviewSelected=record.id;
  reviewTab=record.status;
  reviewQuery='';
  if(reloadEventView){reviewPage=1;reviewTarget=record.id;}
  else reviewPage=Math.floor(reviewRows().findIndex(event=>event.id===record.id)/reviewPageSize)+1;
  evidenceView='现场抓拍';
  if(page==='review')render();else location.hash='review';
  break;
}
case 'review-prev':
case 'review-next':{
  reviewPage+=el.dataset.action==='review-prev'?-1:1;
  evidenceView='现场抓拍';
  const focusControl=()=>{
    const button=$('#review-items [data-action="'+el.dataset.action+'"]:not(:disabled)')||$('#review-items .review-pagination button:not(:disabled)');
    button?.focus({preventScroll:true});
  };
  if(reloadEventView)reloadEventView('review').then(focusControl);
  else {redrawReview();focusControl();}
  break;
}
case 'review-select':{
  const scrollTop=$('#review-items .review-list').scrollTop;
  reviewSelected=el.dataset.id;
  evidenceView='现场抓拍';
  redrawReview();
  $('#review-items .review-list').scrollTop=scrollTop;
  $('#review-items .review-list-item.active')?.focus({preventScroll:true});
  break;
}
case 'evidence-view':evidenceView=el.dataset.view;$('#review-detail').innerHTML=reviewDetail();restoreReviewDepartment();break;
case 'evidence-expand':{const record=state.events.find(r=>r.id===el.dataset.id);modal('事件证据',`<img src="${eventImage(record)}" alt="事件事件抓拍" style="max-height:65vh;object-fit:contain;width:100%">`,button('关闭','close'),true);break;}
case 'ai-parameters':aiParameterDialog();break;
case 'capture-selected':{const a=document.createElement('a');a.href='./assets/'+cameraViews[activeCameraIndex].image;a.download=cameraViews[activeCameraIndex].id+'_演示画面.jpg';a.click();toast('所选演示画面已开始下载');break;}
case 'enlarge-selected':modal('点位预览 · '+cameraViews[activeCameraIndex].name,`<img src="./assets/${cameraViews[activeCameraIndex].image}" alt="所选点位画面" style="width:100%;border-radius:4px">`,button('关闭','close'),true);break;
case 'manual-event':manualEvent();break;
}
});
document.addEventListener('change',e=>{if(e.target.id==='dispatch-dept'&&page==='review'&&reviewSelected){reviewDrafts.set(reviewSelected,{...reviewDrafts.get(reviewSelected),department:e.target.value});}if(e.target.id==='case-priority'&&reviewSelected){const record=state.events.find(r=>r.id===reviewSelected);record.priority=e.target.value;log('调整事件优先级',reviewSelected);}});
document.addEventListener('submit',e=>{if(e.target.id==='ai-form'){closeDialog();return;}if(e.target.id!=='manual-event-form')return;e.preventDefault();const fd=new FormData(e.target);const location=String(fd.get('location')).trim(),note=String(fd.get('note')).trim();if(!location||!note){toast('请填写发生位置和问题描述');return;}const seq=Math.max(...state.events.map(e=>Number(e.id.split('-').at(-1))))+1;const id='SJ-20261028-'+String(seq).padStart(4,'0');const record={id,type:fd.get('type'),district:fd.get('district'),location,note,device:cameraViews[activeCameraIndex].id,time:'14:36:12',confidence:0,status:'待审核',priority:'普通',department:'',history:[],source:'人工登记'};state.events.unshift(record);log('人工登记事件',id);closeDialog();render();toast('已生成待审核演示事件 '+id);});
document.addEventListener('keydown',e=>{if((e.key==='Enter'||e.key===' ')&&e.target.matches('.monitor-feed,.queue-item,.capture-item,.review-list-item')){e.preventDefault();e.target.click();}});
document.addEventListener('click',e=>{const el=e.target.closest('[data-action="transition"]');if(el&&!el.disabled){const record=state.events.find(r=>r.id===el.dataset.id),note=$('#event-note')?.value.trim();if(note||(record?.status==='待审核'&&el.dataset.status==='处置中')||(record?.status==='待核查'&&el.dataset.status==='已结案'))reviewDrafts.delete(el.dataset.id);}if(e.target.closest('[data-action="confirm-reset"]'))reviewDrafts.clear();},true);
if(!window.URBAN_LOCAL)render();
