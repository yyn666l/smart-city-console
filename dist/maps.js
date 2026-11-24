/* Map settings and provider adapters for the business application. */
const UrbanMaps = (() => {
  const providers = {tile:'自定义瓦片 / 坐标网格', amap:'高德地图', baidu:'百度地图'};
  const systems = {WGS84_G2139:'WGS 84 G2139', WGS84_G1762:'WGS 84 G1762',
    WGS84_G1150:'WGS 84 G1150', GCJ02:'GCJ-02', BD09:'BD-09'};
  const credentialFields = {
    amap:[['amapKey','高德 Web Key','应用类型选择 Web 端 JS API'],
      ['amapSecurity','高德 Web 安全密钥','填写与 Web Key 配套的 securityJsCode'],
      ['amapWebServiceKey','高德 Web 服务 Key','供服务端调用使用']],
    baidu:[['baiduKey','百度浏览器端 AK','应用类型选择浏览器端'],
      ['baiduServerKey','百度服务端 AK','供服务端调用使用']]
  };
  const sdkLoads = new Map();
  const defaultSystem = 'WGS84_G2139';
  const defaultCenter = [118.338, 29.715];
  const options = (values, selected) => Object.entries(values).map(([key,label]) =>
    `<option value="${key}" ${selected===key?'selected':''}>${label}</option>`
  ).join('');

  function form(conf){
    const provider = conf.provider || 'tile';
    const credentials = Object.entries(credentialFields).map(([name, fields]) =>
      `<div data-map-provider="${name}" ${provider===name?'':'hidden'}>
        ${fields.map(([key,label,hint])=>`<div class="field">
          <label for="map-${key}">${label}</label><small>${hint}</small>
          <div class="map-credential">
            <input id="map-${key}" name="${key}" type="password" maxlength="160" autocomplete="new-password"
              placeholder="${conf.configured?.[key]?'已保存，留空保留':'请输入密钥'}">
            <button type="button" class="button small" data-map-show="${key}" aria-pressed="false">显示</button>
          </div>
          ${conf.configured?.[key]?'<label class="check-row"><input type="checkbox" name="clear_'+key+'">清除已保存的密钥</label>':''}
        </div>`).join('')}
      </div>`
    ).join('');
    return `<section class="panel map-settings">${panelHead('地图配置')}
      <form class="form-body" id="local-map-form">
        <div class="field">
          <label for="map-coordsys">坐标系</label><small>设备、事件和地图中心的经纬度使用此坐标系。已有经纬度将按所选坐标系读取。</small>
          <select id="map-coordsys" name="coordsys">${options(systems,conf.coordsys||defaultSystem)}</select>
        </div>
        <div class="field">
          <label for="map-geojson-coordsys">GeoJSON 坐标系</label><small>选择边界文件中经纬度的原始坐标系。</small>
          <select id="map-geojson-coordsys" name="geojsonCoordSys">${options(systems,conf.geojsonCoordSys||defaultSystem)}</select>
        </div>
        <div class="field">
          <label for="map-provider">地图提供商</label>
          <select id="map-provider" name="provider">${options(providers,provider)}</select>
        </div>
        ${credentials}
        <details class="model-mapping">
          <summary>中心点与行政区边界</summary>
          <div class="map-advanced">
            <div class="form-grid">
              <div class="field"><label for="map-latitude">中心纬度</label><input id="map-latitude" name="latitude" type="number" step="any" min="-85" max="85" value="${conf.latitude??defaultCenter[1]}" required></div>
              <div class="field"><label for="map-longitude">中心经度</label><input id="map-longitude" name="longitude" type="number" step="any" min="-180" max="180" value="${conf.longitude??defaultCenter[0]}" required></div>
              <div class="field"><label for="map-zoom">缩放级别</label><input id="map-zoom" name="zoom" type="number" min="1" max="19" value="${conf.zoom??13}" required></div>
            </div>
            <div class="field">
              <label for="map-geojson">行政区边界文件</label><small>${conf.hasBoundaries?'已配置边界，可重新上传替换。':'可上传包含 Polygon 或 MultiPolygon 的 GeoJSON 文件。'}</small>
              <input id="map-geojson" name="geojson" type="file" class="form-file" accept=".geojson,.json,application/geo+json">
              ${conf.hasBoundaries?'<label class="check-row"><input type="checkbox" name="clearGeojson">移除已保存的边界</label>':''}
            </div>
          </div>
        </details>
        <div data-map-provider="tile" ${provider==='tile'?'':'hidden'}>
          <div class="field"><label for="map-tile-url">瓦片地址</label><small>留空会显示坐标网格。</small><input id="map-tile-url" name="tileUrl" maxlength="2000" value="${esc(conf.tileUrl||'')}" placeholder="https://map-server/{z}/{x}/{y}.png"></div>
          <div class="field"><label for="map-attribution">底图版权信息</label><input id="map-attribution" name="attribution" maxlength="300" value="${esc(conf.attribution||'')}"></div>
        </div>
        <button class="button primary" type="submit">保存地图配置</button>
      </form></section>`;
  }

  async function formValue(fields){
    const provider = fields.get('provider');
    const payload = {
      provider, coordsys:fields.get('coordsys'), geojsonCoordSys:fields.get('geojsonCoordSys'),
      latitude:Number(fields.get('latitude')), longitude:Number(fields.get('longitude')), zoom:Number(fields.get('zoom')),
      credentials:{}
    };
    if(provider==='tile') {
      payload.tileUrl=fields.get('tileUrl');
      payload.attribution=fields.get('attribution');
    }
    for(const [key] of credentialFields[provider]||[]) {
      const entered=fields.get(key)?.trim();
      if(entered) payload.credentials[key]=entered;
      else if(fields.has('clear_'+key)) payload.credentials[key]=null;
    }
    const file=fields.get('geojson');
    if(file?.size) {
      if(file.size>2*1024*1024) throw new Error('边界文件不能超过 2 MB');
      try { payload.geojson=JSON.parse(await file.text()); }
      catch { throw new Error('边界文件的 GeoJSON 格式无效'); }
    }else if(fields.has('clearGeojson')) payload.geojson=null;
    return payload;
  }

  document.addEventListener('change',event=>{
    if(event.target.id!=='map-provider')return;
    for(const panel of event.target.form.querySelectorAll('[data-map-provider]')) {
      panel.hidden=panel.dataset.mapProvider!==event.target.value;
    }
  });

  document.addEventListener('click',event=>{
    const button=event.target.closest('[data-map-show]');
    if(!button)return;
    const field=button.form.elements.namedItem(button.dataset.mapShow);
    const show=field.type==='password';
    field.type=show?'text':'password';
    button.textContent=show?'隐藏':'显示';
    button.setAttribute('aria-pressed',String(show));
  });

  document.addEventListener('invalid',event=>{
    const advanced=event.target.closest('#local-map-form details');
    if(advanced) advanced.open=true;
  },true);

  function gpsToGcj([lng,lat]){
    if(lng<72.004||lng>137.8347||lat<0.8293||lat>55.8271)return [lng,lat];
    const x=lng-105, y=lat-35, pi=Math.PI;
    const common=(20*Math.sin(6*x*pi)+20*Math.sin(2*x*pi))*2/3;
    const deltaLat=-100+2*x+3*y+.2*y*y+.1*x*y+.2*Math.sqrt(Math.abs(x))+common+
      (20*Math.sin(y*pi)+40*Math.sin(y*pi/3)+160*Math.sin(y*pi/12)+320*Math.sin(y*pi/30))*2/3;
    const deltaLng=300+x+2*y+.1*x*x+.1*x*y+.1*Math.sqrt(Math.abs(x))+common+
      (20*Math.sin(x*pi)+40*Math.sin(x*pi/3)+150*Math.sin(x*pi/12)+300*Math.sin(x*pi/30))*2/3;
    const radians=lat*pi/180, eccentricity=0.006693421622965943, radius=6378245;
    const correction=1-eccentricity*Math.sin(radians)**2;
    return [lng+deltaLng*180*Math.sqrt(correction)/(radius*Math.cos(radians)*pi),
      lat+deltaLat*180*correction**1.5/(radius*(1-eccentricity)*pi)];
  }

  function gcjToBd([lng,lat]){
    const factor=Math.PI*3000/180;
    const distance=Math.hypot(lng,lat)+.00002*Math.sin(lat*factor);
    const angle=Math.atan2(lat,lng)+.000003*Math.cos(lng*factor);
    return [distance*Math.cos(angle)+.0065,distance*Math.sin(angle)+.006];
  }

  function bdToGcj([lng,lat]){
    const factor=Math.PI*3000/180;
    const x=lng-.0065, y=lat-.006;
    const distance=Math.hypot(x,y)-.00002*Math.sin(y*factor);
    const angle=Math.atan2(y,x)-.000003*Math.cos(x*factor);
    return [distance*Math.cos(angle),distance*Math.sin(angle)];
  }

  function project(point, from, to){
    const source=from==='BD09'||from==='GCJ02'?from:'WGS84';
    if(source===to)return point;
    const gcj=source==='BD09'?bdToGcj(point):source==='WGS84'?gpsToGcj(point):point;
    if(to==='GCJ02')return gcj;
    if(to==='BD09')return gcjToBd(gcj);
    let gps=gcj;
    for(let step=0;step<3;step++) {
      const shifted=gpsToGcj(gps);
      gps=[gps[0]+gcj[0]-shifted[0],gps[1]+gcj[1]-shifted[1]];
    }
    return gps;
  }

  function loadSdk(provider,key){
    const existing=sdkLoads.get(provider);
    if(existing?.key===key)return existing.promise;
    if(existing){
      location.reload();
      throw new Error('正在重新加载地图');
    }
    const callback=provider==='amap'?'urbanAmapReady':'urbanBaiduReady';
    const script=document.createElement('script');
    const params=new URLSearchParams({callback});
    if(provider==='amap') {
      params.set('key',key);
      params.set('v','2.0');
      window._AMapSecurityConfig={serviceHost:location.origin+'/_AMapService'};
      script.src='https://webapi.amap.com/maps?'+params;
    }else{
      params.set('ak',key);
      params.set('v','1.0');
      params.set('type','webgl');
      script.src='https://api.map.baidu.com/api?'+params;
    }
    script.referrerPolicy='strict-origin-when-cross-origin';
    const promise=new Promise((resolve,reject)=>{
      const finish=(sdk)=>{
        clearTimeout(timer);
        delete window[callback];
        if(sdk?.Map)resolve(sdk);
        else {
          script.remove();
          sdkLoads.delete(provider);
          reject(new Error('地图服务加载失败，请检查密钥与域名白名单'));
        }
      };
      const timer=setTimeout(()=>finish(null),12000);
      window[callback]=()=>finish(provider==='amap'?window.AMap:window.BMapGL);
      script.onerror=()=>finish(null);
      document.head.append(script);
    });
    sdkLoads.set(provider,{key,promise});
    return promise;
  }

  function markerLayer(markers,create,move,remove){
    const pins=new Map();
    const update=next=>{
      const retained=new Set(next.map(marker=>marker.id));
      for(const [id,entry] of pins){
        if(!retained.has(id)){remove(entry.pin);pins.delete(id);}
      }
      for(const marker of next){
        let entry=pins.get(marker.id);
        if(entry){entry.marker=marker;move(entry.pin,marker);}
        else{
          entry={marker};
          entry.pin=create(entry);
          pins.set(marker.id,entry);
        }
      }
    };
    update(markers);
    return {update,pins};
  }

  function buildMap(element,{provider,sdk,conf,markers,polygons,center,register}){
    const zoom=conf.zoom??13;
    const devices=markers.filter(marker=>marker.device);
    const outline='#397baf';
    if(provider==='amap'){
      const map=new sdk.Map(element,{center,zoom:Math.max(2,zoom)});
      register(()=>map.destroy());
      const info=new sdk.InfoWindow({offset:new sdk.Pixel(0,-24)});
      const layer=markerLayer(markers,entry=>{
        const pin=new sdk.Marker({position:entry.marker.position,title:entry.marker.title});
        pin.on('click',()=>{info.setContent(entry.marker.popup);info.open(map,pin.getPosition());});
        map.add(pin);
        return pin;
      },(pin,marker)=>{pin.setPosition(marker.position);pin.setTitle(marker.title);},pin=>map.remove(pin));
      map.add(polygons.map(path=>new sdk.Polygon({path,strokeColor:outline,fillOpacity:.12})));
      if(devices.length>1)map.setFitView(devices.map(marker=>layer.pins.get(marker.id).pin),false,undefined,16);
      if(devices.length===1)map.setCenter(devices[0].position);
      return layer.update;
    }
    if(provider==='baidu'){
      const point=([lng,lat])=>new sdk.Point(lng,lat);
      const map=new sdk.Map(element);
      register(()=>map.destroy());
      map.centerAndZoom(point(center),Math.max(3,zoom));
      const layer=markerLayer(markers,entry=>{
        const pin=new sdk.Marker(point(entry.marker.position),{title:entry.marker.title});
        pin.addEventListener('click',()=>map.openInfoWindow(new sdk.InfoWindow(entry.marker.popup),pin.getPosition()));
        map.addOverlay(pin);
        return pin;
      },(pin,marker)=>{pin.setPosition(point(marker.position));pin.setTitle(marker.title);},pin=>map.removeOverlay(pin));
      for(const polygon of polygons)for(const ring of polygon){
        map.addOverlay(new sdk.Polyline(ring.map(point),{strokeColor:outline,strokeWeight:2}));
      }
      if(devices.length>1)map.setViewport(devices.map(marker=>point(marker.position)));
      if(devices.length===1)map.setCenter(point(devices[0].position));
      return layer.update;
    }
    const latLng=([lng,lat])=>[lat,lng];
    const map=L.map(element,{attributionControl:!!conf.attribution,zoomAnimation:false,fadeAnimation:false}).setView(latLng(center),zoom);
    register(()=>map.remove());
    if(conf.tileUrl)L.tileLayer(conf.tileUrl,{maxZoom:19,attribution:esc(conf.attribution||'')}).addTo(map);
    else {
      const Grid=L.GridLayer.extend({createTile(coord){
        const tile=document.createElement('div');
        tile.className='coordinate-tile';
        tile.textContent=`${coord.z} / ${coord.x} / ${coord.y}`;
        return tile;
      }});
      new Grid().addTo(map);
    }
    const layer=markerLayer(markers,entry=>{
      const icon=L.divIcon({className:'coordinate-dot'+(entry.marker.device?'':' event-point'),iconSize:[15,15]});
      return L.marker(latLng(entry.marker.position),{icon}).addTo(map).bindPopup(entry.marker.popup);
    },(pin,marker)=>{pin.setLatLng(latLng(marker.position));pin.setPopupContent(marker.popup);},pin=>map.removeLayer(pin));
    for(const polygon of polygons)L.polygon(polygon.map(ring=>ring.map(latLng)),{color:outline,fillOpacity:.12}).addTo(map);
    if(devices.length)map.fitBounds(L.latLngBounds(devices.map(marker=>latLng(marker.position))).pad(.15),{maxZoom:16,animate:false});
    return layer.update;
  }

  function locationLabel(device){
    if(!device.location_updated_at)return '手动登记';
    const time=new Date(device.location_updated_at);
    const age=Date.now()-time.getTime();
    const accuracy=Number.isFinite(device.location_accuracy)?` · ±${Math.round(device.location_accuracy)} 米`:'';
    return `${age>30000?'定位暂未更新 · ':''}${time.toLocaleString('zh-CN',{hour12:false})}${accuracy}`;
  }

  function mount(element,conf,devices,events,getRuntime){
    let active=true;
    let destroy=()=>{};
    let updateMarkers=null;
    const provider=conf.provider||'tile';
    let target='WGS84';
    const markers=()=>{
      const coordinates=entry=>project([entry.longitude,entry.latitude],entry.coordinate_system||conf.coordsys,target);
      return [...devices.filter(validPoint).map(device=>({
        id:'device/'+device.id,device:true,position:coordinates(device),title:device.name,
        popup:`<b>${esc(device.name)}</b><br>${esc(device.location)}<br>${device.latitude.toFixed(6)}, ${device.longitude.toFixed(6)}<br>${esc(locationLabel(device))}<br><a href="#video">查看视频</a>`})),
        ...events.filter(validPoint).map(event=>({
          id:'event/'+event.id,device:false,position:coordinates(event),title:event.type,
          popup:`${esc(event.type)} · ${esc(event.status)}<br>${esc(event.location)}`}))];
    };
    const render=(kind,sdk,boundaries)=>{
      target={amap:'GCJ02',baidu:'BD09',tile:'WGS84'}[kind];
      const center=project([conf.longitude??defaultCenter[0],conf.latitude??defaultCenter[1]],conf.coordsys,target);
      const polygons=boundaries.map(polygon=>polygon.map(ring=>ring.map(point=>project(point,conf.geojsonCoordSys,target))));
      updateMarkers=buildMap(element,{provider:kind,sdk,conf,markers:markers(),center,polygons,register:cleanup=>{destroy=cleanup;}});
    };
    (async()=>{
      const status=document.createElement('div');
      status.className='local-empty';
      status.textContent='正在加载地图';
      element.append(status);
      let boundaries=[];
      try{
        if(provider!=='tile'||conf.hasBoundaries){
          const data=await getRuntime();
          boundaries=data.boundaries;
          const sdk=provider==='tile'?null:await loadSdk(provider,data.key);
          if(!active||!element.isConnected)return;
          status.remove();
          render(provider,sdk,boundaries);
        }else{
          status.remove();
          render('tile',null,boundaries);
        }
      }catch{
        if(!active||!element.isConnected)return;
        destroy();
        element.replaceChildren();
        const feedback=document.createElement('div');
        feedback.className='map-load-status';
        feedback.setAttribute('role','status');
        feedback.textContent='地图服务加载失败，请检查提供商密钥与网络连接。';
        element.before(feedback);
        if(window.L)render('tile',null,boundaries);
      }
    })();
    const dispose=()=>{active=false;destroy();};
    dispose.update=(nextDevices,nextEvents)=>{
      if(!active)return;
      devices=nextDevices;
      events=nextEvents;
      updateMarkers?.(markers());
    };
    return dispose;
  }
  const validPoint=entry=>Number.isFinite(entry.longitude)&&Number.isFinite(entry.latitude);
  return {form,formValue,mount,locationLabel};
})();

