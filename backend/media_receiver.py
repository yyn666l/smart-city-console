import hashlib
import json
import os
import re
from http.client import HTTPConnection, HTTPException as TransportError
from urllib.parse import quote, unquote, urlsplit
from uuid import UUID

from cryptography.fernet import InvalidToken
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select

from .device_types import ELECTRIC_PATROL
from .security import decrypt, encrypt, roles
from .store import Device, Session, audit, begin_sqlite_write, visible

router = APIRouter(prefix='/api/media-receiver')
ADMIN = Depends(roles('admin'))
AUTO_PHONE_PATH = re.compile(r'patrol-[0-9a-f]{12}')

PUBLISHERS = {
    'rtmpConn': ('RTMP', 'rtmp/conns'),
    'srtConn': ('SRT', 'srt/conns'),
}


def local_port(key, default):
    try:
        port = int(os.environ.get(key, default))
        if 0 < port <= 65535:
            return port
    except ValueError:
        pass
    raise HTTPException(503, 'MediaMTX 本机端口配置无效')


def receiver_request(resource, method='GET', *, allow_missing=False):
    port = local_port('URBAN_MEDIAMTX_API_PORT', 9997)
    connection = HTTPConnection('127.0.0.1', port, timeout=2)
    try:
        connection.request(method, '/v3/' + resource)
        with connection.getresponse() as response:
            if response.status == 404 and allow_missing:
                return None
            if response.status == 404 and method == 'POST':
                raise HTTPException(409, '该推流会话已结束，请刷新后重试')
            if response.status != 200:
                raise HTTPException(502, 'MediaMTX 控制接口未接受请求，请检查 API 版本和本机访问权限')
            return json.loads(response.read())
    except (OSError, TransportError) as exc:
        raise HTTPException(503, '无法连接 MediaMTX，请检查接收服务和本机控制接口') from exc
    except (ValueError, UnicodeError) as exc:
        raise HTTPException(502, 'MediaMTX 返回的数据格式无效') from exc
    finally:
        connection.close()


def receiver_paths():
    page = 0
    while True:
        data = receiver_request(f'paths/list?page={page}&itemsPerPage=100')
        if not isinstance(data, dict) or not isinstance(data.get('items'), list):
            raise HTTPException(502, 'MediaMTX 未返回流列表')
        yield from data['items']
        page += 1
        if page >= data.get('pageCount', 1):
            break


def linked_devices(db, port, include_hidden=False):
    devices = {}
    query = select(Device).where(Device.source_cipher != '').order_by(Device.created_at.desc())
    if not include_hidden:
        query = query.where(visible(Device))
    for device in db.scalars(query):
        if device.data.get('asset_id'):
            continue
        try:
            source = urlsplit(decrypt(device.source_cipher))
            if source.scheme == 'rtsp' and source.hostname in ('127.0.0.1', 'localhost', '::1') and (source.port or 554) == port:
                devices.setdefault(unquote(source.path.removeprefix('/')), {
                    'id': device.id, 'name': device.data['name'],
                })
        except (InvalidToken, ValueError):
            continue
    return devices


def rtsp_url(port, name):
    return f"rtsp://127.0.0.1:{port}/{quote(name, safe='/')}"


def current_publisher(path):
    source = path.get('source') or {}
    protocol, endpoint = PUBLISHERS.get(source.get('type'), ('', ''))
    try:
        session_id = str(UUID(source['id'])) if endpoint else None
    except (KeyError, ValueError, TypeError, AttributeError):
        session_id = None
    return protocol, endpoint, session_id


def enroll_online_phones():
    names = {
        path['name'] for path in receiver_paths()
        if AUTO_PHONE_PATH.fullmatch(path['name'])
        and path.get('online', path.get('ready', False))
        and current_publisher(path)[2]
    }
    if not names:
        return
    port = local_port('URBAN_MEDIAMTX_RTSP_PORT', 8554)
    identifiers = {
        name: 'SB-' + hashlib.sha256(f'mediamtx:{name}'.encode()).hexdigest()[:16]
        for name in names
    }
    with Session() as db:
        known_ids = set(db.scalars(select(Device.id).where(Device.id.in_(identifiers.values()))))
        if known_ids == set(identifiers.values()):
            return
        linked = linked_devices(db, port, include_hidden=True)
        pending = {name for name, identifier in identifiers.items() if identifier not in known_ids and name not in linked}
    if not pending:
        return
    with Session.begin() as db:
        begin_sqlite_write(db)
        linked = linked_devices(db, port, include_hidden=True)
        for name in sorted(pending):
            identifier = identifiers[name]
            # The stable ID also preserves an administrator's removal or source edit.
            if name in linked or db.get(Device, identifier):
                continue
            db.add(Device(id=identifier, source_cipher=encrypt(rtsp_url(port, name)), data={
                'name': f'{ELECTRIC_PATROL} {name.removeprefix("patrol-")}',
                'type': ELECTRIC_PATROL,
                'location': '待补充',
                'district': '待补充',
                'protocol': 'RTSP',
                'vehicle_no': '',
                'camera_view': '',
            }))
            audit(db, '系统', '自动添加电动车巡查点位', identifier, {'stream': name})


def public_path(path, port, devices):
    name = path['name']
    protocol, _, session_id = current_publisher(path)
    tracks = []
    for track in path.get('tracks2') or []:
        props = track.get('codecProps') or {}
        tracks.append({'codec': track.get('codec'), 'width': props.get('width'), 'height': props.get('height')})
    if not tracks:
        tracks = [{'codec': codec} for codec in path.get('tracks') or []]
    return {
        'name': name,
        'online': path.get('online', path.get('ready', False)),
        'available': path.get('available', path.get('ready', False)),
        'protocol': protocol,
        'session': session_id,
        'tracks': tracks,
        'readers': len(path.get('readers') or []),
        'rtsp_url': rtsp_url(port, name),
        'device': devices.get(name),
    }


@router.get('')
def status(_user=ADMIN):
    port = local_port('URBAN_MEDIAMTX_RTSP_PORT', 8554)
    paths = list(receiver_paths())
    with Session() as db:
        devices = linked_devices(db, port)
    return {'streams': [public_path(path, port, devices) for path in paths]}


class DisconnectRequest(BaseModel):
    name: str = Field(min_length=1, max_length=1024)
    session: UUID


@router.post('/disconnect')
def disconnect(command: DisconnectRequest, user=ADMIN):
    for path in receiver_paths():
        if path['name'] != command.name:
            continue
        protocol, endpoint, session_id = current_publisher(path)
        if session_id != str(command.session):
            break
        receiver_request(f'{endpoint}/kick/{session_id}', 'POST')
        with Session.begin() as db:
            audit(db, user, '断开 MediaMTX 推流会话', command.name, {'protocol': protocol})
        return {'ok': True}
    raise HTTPException(409, '该推流会话已变化，请刷新后重试')
