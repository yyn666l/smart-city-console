import json
from math import isfinite
import re

import httpx
from fastapi import HTTPException, Response

from .security import checked_url, decrypt, encrypt

PROVIDERS = {'tile', 'amap', 'baidu'}
COORD_SYSTEMS = {'WGS84_G1150', 'WGS84_G1762', 'WGS84_G2139', 'GCJ02', 'BD09'}
CREDENTIALS = ('amapKey', 'amapSecurity', 'amapWebServiceKey', 'baiduKey', 'baiduServerKey')
DEFAULTS = {'provider': 'tile', 'coordsys': 'WGS84_G2139', 'geojsonCoordSys': 'WGS84_G2139'}


def public(data):
    settings = {**DEFAULTS, **{key: data[key] for key in
                ('provider', 'coordsys', 'geojsonCoordSys', 'tileUrl', 'attribution',
                 'latitude', 'longitude', 'zoom') if key in data}}
    settings['configured'] = {key: bool(data.get(key)) for key in CREDENTIALS}
    settings['hasBoundaries'] = bool(data.get('boundaries'))
    return settings


def browser(data):
    provider = data.get('provider', 'tile')
    key_field = {'amap': 'amapKey', 'baidu': 'baiduKey'}.get(provider)
    return {'key': decrypt(data.get(key_field, '')) if key_field else '',
            'boundaries': data.get('boundaries', [])}


def boundary_polygons(geojson):
    if geojson is None:
        return []
    if not isinstance(geojson, dict):
        raise HTTPException(422, '请选择有效的 GeoJSON 边界文件')
    if geojson.get('type') == 'FeatureCollection':
        features = geojson.get('features')
        if not isinstance(features, list) or len(features) > 500:
            raise HTTPException(422, 'GeoJSON 最多支持 500 个要素')
    else:
        features = [geojson]
    polygons = []
    count = 0
    for feature in features:
        if not isinstance(feature, dict):
            raise HTTPException(422, 'GeoJSON 要素格式无效')
        geometry = feature.get('geometry') if feature.get('type') == 'Feature' else feature
        if not isinstance(geometry, dict):
            raise HTTPException(422, 'GeoJSON 边界缺少几何数据')
        kind, coordinates = geometry.get('type'), geometry.get('coordinates')
        if kind not in ('Polygon', 'MultiPolygon') or not isinstance(coordinates, list) or not coordinates:
            raise HTTPException(422, '边界文件须为 Polygon 或 MultiPolygon')
        for polygon in [coordinates] if kind == 'Polygon' else coordinates:
            if not isinstance(polygon, list) or not polygon:
                raise HTTPException(422, 'GeoJSON 多边形格式无效')
            rings = []
            for ring in polygon:
                if not isinstance(ring, list) or len(ring) < 4 or ring[0] != ring[-1]:
                    raise HTTPException(422, 'GeoJSON 边界必须闭合')
                count += len(ring)
                if count > 25000:
                    raise HTTPException(422, '边界文件最多支持 25000 个坐标点，请先简化边界')
                points = []
                for point in ring:
                    if (not isinstance(point, list) or len(point) < 2
                            or not all(type(n) in (int, float) and low <= n <= high and isfinite(n)
                                       for n, low, high in zip(point[:2], [-180, -90], [180, 90]))):
                        raise HTTPException(422, 'GeoJSON 坐标必须使用有效的经度、纬度')
                    points.append(point[:2])
                rings.append(points)
            polygons.append(rings)
    if not polygons:
        raise HTTPException(422, 'GeoJSON 中没有可显示的边界')
    return polygons


def validate(body, previous):
    value = {**DEFAULTS, **previous}
    for key, choices in (('provider', PROVIDERS), ('coordsys', COORD_SYSTEMS), ('geojsonCoordSys', COORD_SYSTEMS)):
        selected = body.get(key, value[key])
        if not isinstance(selected, str) or selected not in choices:
            raise HTTPException(422, '请选择有效的地图提供商和坐标系')
        value[key] = selected
    for key, limit in (('tileUrl', 2000), ('attribution', 300)):
        raw = body.get(key, value.get(key, ''))
        if not isinstance(raw, str) or len(raw.strip()) > limit:
            raise HTTPException(422, '瓦片地址或底图版权信息格式无效')
        value[key] = raw.strip()
    if value['tileUrl']:
        checked_url(value['tileUrl'])
    for key, low, high in (('latitude', -85, 85), ('longitude', -180, 180), ('zoom', 1, 19)):
        number = body.get(key, value.get(key))
        if type(number) not in (float, int) or not low <= number <= high:
            raise HTTPException(422, f'{key} 超出允许范围')
        value[key] = number
    keys = body.get('credentials', {})
    if not isinstance(keys, dict) or not set(keys).issubset(CREDENTIALS):
        raise HTTPException(422, '地图密钥字段无效')
    for key, raw in keys.items():
        if raw is None:
            value[key] = ''
        elif isinstance(raw, str) and re.fullmatch(r'[A-Za-z0-9_-]{1,160}', raw.strip()):
            value[key] = encrypt(raw.strip())
        else:
            raise HTTPException(422, '地图密钥只接受字母、数字、下划线和连字符')
    required = {'amap': ('amapKey', 'amapSecurity'), 'baidu': ('baiduKey',)}
    if any(not value.get(key) for key in required.get(value['provider'], ())):
        raise HTTPException(422, '请填写当前提供商的浏览器密钥和配套安全密钥')
    if 'geojson' in body:
        value['boundaries'] = boundary_polygons(body['geojson'])
    return value


def amap_proxy(path, request, settings):
    if settings.get('provider') != 'amap' or not settings.get('amapSecurity'):
        raise HTTPException(404, '高德地图未启用')
    if not re.fullmatch(r'(?:v3/(?:assistant|config|log)|v4/map)(?:/[a-zA-Z0-9_-]+){1,4}', path):
        raise HTTPException(404, '地图服务路径无效')
    if len(request.url.query) > 12000:
        raise HTTPException(414, '地图请求过长')
    params = [(key, value) for key, value in request.query_params.multi_items()
              if key.lower() not in ('jscode', 'key', 'callback', 'output')]
    security_code = decrypt(settings['amapSecurity'])
    params.extend((('key', decrypt(settings['amapKey'])), ('jscode', security_code),
                   ('output', 'JSON')))
    upstream = 'https://webapi.amap.com' if path == 'v4/map/styles' else 'https://restapi.amap.com'
    try:
        with httpx.Client(timeout=8, follow_redirects=False, trust_env=False) as client:
            result = client.get(f'{upstream}/{path}', params=params, headers={
                'Referer': f'{request.url.scheme}://{request.url.netloc}/',
            })
            result.raise_for_status()
        payload = result.json()
    except (httpx.HTTPError, ValueError):
        raise HTTPException(502, '高德地图服务暂不可用') from None
    content = json.dumps(payload, ensure_ascii=True, separators=(',', ':'))
    if security_code in content:
        raise HTTPException(502, '高德地图服务返回异常')
    callback = request.query_params.get('callback')
    if callback:
        if not re.fullmatch(r'[a-zA-Z_$][\w$]*', callback, re.ASCII):
            raise HTTPException(422, '地图回调无效')
        return Response(callback + '(' + content + ');', media_type='application/javascript',
                        headers={'Cache-Control': 'no-store'})
    return Response(content, media_type='application/json', headers={'Cache-Control': 'no-store'})

