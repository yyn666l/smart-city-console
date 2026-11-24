"""Authenticated location reporting scoped to one camera stream."""
import hmac
import re
import secrets
import time
from urllib.parse import parse_qs, quote, unquote, urlsplit

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from . import media_receiver
from .security import decrypt, roles, token_hash
from .store import Device, Session, Setting, audit, begin_sqlite_write, now, visible

router = APIRouter(prefix='/api')
ADMIN = Depends(roles('admin'))


def phone_device(db, identifier):
    row = db.scalar(select(Device).where(Device.id == identifier, visible(Device)).with_for_update())
    if row is None:
        raise HTTPException(404, '设备不存在或已移除')
    return row


def stream_name(row):
    source = urlsplit(decrypt(row.source_cipher))
    if source.scheme not in ('rtsp', 'rtsps', 'rtmp') or row.data.get('asset_id'):
        raise HTTPException(409, '请先将手机视频流加入采集设备')
    name = unquote(source.path.lstrip('/'))
    if not name:
        raise HTTPException(409, '设备尚未配置视频流名称')
    return name


@router.post('/devices/{identifier}/mobile-location-token')
def issue_token(identifier: str, user=ADMIN):
    token = identifier + '.' + secrets.token_urlsafe(32)
    with Session.begin() as db:
        begin_sqlite_write(db)
        row = phone_device(db, identifier)
        stream_name(row)
        key = 'mobile-location:' + identifier
        setting = db.get(Setting, key)
        value = {**(setting.value if setting else {}), 'token_hash': token_hash(token)}
        if setting is None:
            db.add(Setting(key=key, value=value))
        else:
            setting.value = value
        audit(db, user, '生成手机定位接入码', identifier)
    return {'token': token}


@router.delete('/devices/{identifier}/mobile-location-token')
def revoke_token(identifier: str, user=ADMIN):
    with Session.begin() as db:
        begin_sqlite_write(db)
        phone_device(db, identifier)
        setting = db.get(Setting, 'mobile-location:' + identifier)
        if setting is None:
            db.add(Setting(key='mobile-location:' + identifier, value={'auto_disabled': True}))
        else:
            setting.value = {'auto_disabled': True}
        audit(db, user, '停用手机定位上报', identifier)
    return {'ok': True}


@router.put('/devices/{identifier}/mobile-location-token')
def enable_automatic_location(identifier: str, user=ADMIN):
    with Session.begin() as db:
        begin_sqlite_write(db)
        phone_device(db, identifier)
        setting = db.get(Setting, 'mobile-location:' + identifier)
        if setting is not None:
            setting.value = {key: value for key, value in setting.value.items() if key != 'auto_disabled'}
        audit(db, user, '允许手机自动上报位置', identifier)
    return {'ok': True}


def check_live_publisher(name, secret):
    if not all(part and part not in ('.', '..') for part in name.split('/')):
        raise HTTPException(422, '推流名称无效')
    path = media_receiver.receiver_request('paths/get/' + quote(name, safe='/'), allow_missing=True)
    _, endpoint, session = media_receiver.current_publisher(path or {})
    if not session or not path.get('online', path.get('ready', False)):
        raise HTTPException(425, '等待视频推流上线')
    publisher = media_receiver.receiver_request(f'{endpoint}/get/{session}', allow_missing=True)
    if not publisher or publisher.get('path') != name or publisher.get('state') != 'publish':
        raise HTTPException(425, '等待视频推流上线')
    proof = parse_qs(publisher.get('query') or '').get('citypatrol_location', [])
    if len(proof) != 1 or not hmac.compare_digest(proof[0].encode(), token_hash(secret).encode()):
        raise HTTPException(425, '等待当前手机的视频推流上线')


class LocationReport(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False, strict=True)
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)
    accuracy: float = Field(ge=0, le=100000)
    captured_at: float = Field(gt=0)
    stream: str = Field(min_length=1, max_length=1024)


@router.post('/mobile-location')
def receive_location(report: LocationReport, request: Request):
    authorization = request.headers.get('authorization', '')
    token = authorization.removeprefix('Bearer ')
    if not authorization.startswith('Bearer ') or len(token) > 200 or '.' not in token:
        raise HTTPException(401, '定位接入码无效')
    identifier, secret = token.split('.', 1)
    automatic = identifier == 'auto'
    if automatic:
        if not re.fullmatch(r'[a-f0-9]{32}', secret):
            raise HTTPException(401, '定位连接无效')
        check_live_publisher(report.stream, secret)
    with Session.begin() as db:
        begin_sqlite_write(db)
        if automatic:
            port = media_receiver.local_port('URBAN_MEDIAMTX_RTSP_PORT', 8554)
            linked = media_receiver.linked_devices(db, port, include_hidden=True).get(report.stream)
            if linked is None:
                raise HTTPException(425, '等待平台添加该视频点位')
            identifier = linked['id']
        setting = db.get(Setting, 'mobile-location:' + identifier)
        options = setting.value if setting else {}
        if automatic and options.get('auto_disabled'):
            raise HTTPException(403, '此设备已停用自动位置上报')
        if not automatic and not hmac.compare_digest(options.get('token_hash', ''), token_hash(token)):
            raise HTTPException(401, '定位接入码无效或已停用')
        row = phone_device(db, identifier)
        if report.stream != stream_name(row):
            raise HTTPException(409, '定位连接与当前推流名称不一致')
        if not time.time() - 120 <= report.captured_at <= time.time() + 30:
            raise HTTPException(422, '定位时间已过期，请检查手机时间和定位状态')
        previous = row.data.get('location_captured_at', 0)
        if report.captured_at <= previous:
            return {'ok': True, 'applied': False}
        row.data = {
            **row.data,
            'latitude': report.latitude,
            'longitude': report.longitude,
            'coordinate_system': 'WGS84',
            'location_accuracy': report.accuracy,
            'location_captured_at': report.captured_at,
            'location_updated_at': now(),
        }
    return {'ok': True, 'applied': True}
