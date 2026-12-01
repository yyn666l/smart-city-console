import asyncio
import csv
import hashlib
import io
from ipaddress import ip_address, ip_network
import json
import logging
import mimetypes
import os
import re
import secrets
import shutil
import sqlite3
import threading
import time
import zipfile
from collections import defaultdict, deque
from contextlib import asynccontextmanager, closing, suppress
from datetime import date
from pathlib import Path
from typing import Literal
from urllib.parse import quote, urlsplit

from fastapi import Depends, FastAPI, File, HTTPException, Query, Request, Response, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from PIL import Image, UnidentifiedImageError
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from . import services, video, cloud, recordings, storage, storage_items, history, media_receiver, maps, device_types, mobile_location, event_queries
from .security import checked_url, current_user, decrypt, encrypt, password_hash, roles, same_origin, token_hash, user_dict, verify_password
from .store import Asset, Audit, Case, DATA, DEFAULTS, DISTRICTS, Delivery, DetectionJob, Device, EventKind, LoginSession, Recording, ROOT, Session, Setting, User, asset_path, audit, beijing, begin_sqlite_write, case_dict, config, hide, init_db, now, uid, visible

log = logging.getLogger(__name__)
setup_lock = threading.Lock()
login_attempts = defaultdict(deque)
READ = Depends(current_user)
ADMIN = Depends(roles('admin'))
WRITE = Depends(roles('admin', 'reviewer', 'operator'))
REVIEW = Depends(roles('admin', 'reviewer'))


async def background():
    while True:
        await asyncio.sleep(5)
        try:
            await asyncio.to_thread(services.delivery_tick)
        except Exception:
            # A failed transport must never take down the business API.
            pass


async def recording_background():
    await asyncio.to_thread(recordings.recover)
    while True:
        try:
            await asyncio.to_thread(recordings.tick)
        except Exception:
            log.exception('录像服务轮询失败')
        await asyncio.sleep(3)


async def storage_background():
    while True:
        await asyncio.sleep(60)
        try:
            await asyncio.to_thread(storage.run_scheduled_cleanup)
        except Exception:
            log.exception('定期清理失败')


async def media_receiver_background():
    while True:
        try:
            await asyncio.to_thread(media_receiver.enroll_online_phones)
        except HTTPException:
            pass
        except Exception:
            log.exception('自动接入手机视频失败')
        await asyncio.sleep(4)


@asynccontextmanager
async def lifespan(app):
    init_db()
    with Session.begin() as db:
        db.query(Delivery).filter(Delivery.state == 'sending').update({'state': 'retrying'})
    task = asyncio.create_task(background())
    recording_task = asyncio.create_task(recording_background())
    storage_task = asyncio.create_task(storage_background())
    media_task = asyncio.create_task(media_receiver_background())
    try:
        yield
    finally:
        task.cancel()
        recording_task.cancel()
        storage_task.cancel()
        media_task.cancel()
        with suppress(asyncio.CancelledError):
            await recording_task
        await asyncio.to_thread(recordings.shutdown)
        video.shutdown()
        from .detection import shutdown
        shutdown()


app = FastAPI(title='智慧城管业务接口', version='3.2.0', lifespan=lifespan, docs_url='/api/docs', openapi_url='/api/openapi.json')
app.include_router(media_receiver.router)
app.include_router(mobile_location.router)

mobile_location_cidr = os.environ.get('URBAN_MOBILE_LOCATION_CIDR')
mobile_location_network = ip_network(mobile_location_cidr, strict=False) if mobile_location_cidr else None


@app.middleware('http')
async def security_headers(request, call_next):
    try:
        if mobile_location_network is not None:
            peer = ip_address(request.client.host) if request.client else None
            local = peer is not None and peer.is_loopback
            mobile_report = (
                peer is not None and peer in mobile_location_network
                and request.method == 'POST' and request.url.path == '/api/mobile-location'
            )
            if not local and not mobile_report:
                raise HTTPException(403, '此入口仅供局域网手机上报位置')
        if request.url.path.startswith('/api/') and request.method not in ['GET', 'HEAD', 'OPTIONS']:
            same_origin(request)
        response = await call_next(request)
    except HTTPException as exc:
        response = JSONResponse({'detail': exc.detail}, status_code=exc.status_code)
    response.headers['X-Content-Type-Options'] = 'nosniff'
    response.headers['X-Frame-Options'] = 'DENY'
    response.headers['Referrer-Policy'] = 'same-origin'
    if request.url.path.startswith('/api/'):
        response.headers['Cache-Control'] = 'no-store'
    return response


def text(body, key, minimum=0, maximum=500, default=''):
    value = body.get(key, default)
    if not isinstance(value, str) or not minimum <= len(value.strip()) <= maximum:
        raise HTTPException(422, f'{key} 长度应为 {minimum} 至 {maximum} 个字符')
    return value.strip()


def numeric(body, key, low, high, default=None):
    value = body.get(key, default)
    if isinstance(value, bool) or not isinstance(value, (float, int)) or not low <= value <= high:
        raise HTTPException(422, key + ' 超出允许范围')
    return value


def session_cookie(response, user):
    raw = secrets.token_urlsafe(40)
    with Session.begin() as db:
        db.add(LoginSession(token_hash=token_hash(raw), user_id=user.id, expires=time.time() + 12 * 3600))
    response.set_cookie('urban_session', raw, max_age=12 * 3600, httponly=True, samesite='strict', secure=os.environ.get('URBAN_HTTPS') == '1')


@app.get('/api/health')
def health():
    with Session() as db:
        setup = db.scalar(select(func.count()).select_from(User)) == 0
    return {'ok': True, 'version': '3.2.0', 'setupRequired': setup, 'mode': 'local', 'time': now()}


@app.post('/api/setup')
def setup(body: dict, response: Response, request: Request):
    if request.client and request.client.host not in ('127.0.0.1', '::1', 'testclient'):
        raise HTTPException(403, '首次初始化请在服务器本机完成')
    username = text(body, 'username', 3, 60)
    password = text(body, 'password', 10, 128)
    with setup_lock, Session.begin() as db:
        if db.scalar(select(func.count()).select_from(User)):
            raise HTTPException(409, '系统已初始化')
        user = User(id=uid('USR'), username=username, name=text(body, 'name', 1, 80, '系统管理员'), role='admin', password=password_hash(password))
        db.add(user)
        audit(db, user, '完成系统初始化')
    session_cookie(response, user)
    return user_dict(user)


@app.post('/api/login')
def login(body: dict, request: Request, response: Response):
    key = request.client.host if request.client else 'local'
    attempts = login_attempts[key]
    while attempts and attempts[0] < time.time() - 300:
        attempts.popleft()
    if len(attempts) >= 12:
        raise HTTPException(429, '登录尝试过多，请稍后重试')
    attempts.append(time.time())
    with Session.begin() as db:
        user = db.scalar(select(User).where(User.username == text(body, 'username', 1, 60)))
        if not user or not user.active or not verify_password(text(body, 'password', 1, 128), user.password):
            raise HTTPException(401, '账号或密码错误')
        audit(db, user, '登录系统')
    attempts.clear()
    session_cookie(response, user)
    return user_dict(user)


@app.get('/api/session')
def whoami(user=READ):
    return user_dict(user)


def public_preferences(data):
    preferences = {'theme': data.get('theme', 'light'), 'liquidGlass': data.get('liquidGlass') is True}
    accent = data.get('accentColor')
    if isinstance(accent, str) and re.fullmatch(r'#[0-9a-fA-F]{6}', accent):
        preferences['accentColor'] = accent.lower()
    return preferences


@app.get('/api/preferences')
def preferences(user=READ):
    with Session() as db:
        row = db.get(Setting, 'preferences:' + user.id)
        return public_preferences(row.value if row else {})


@app.put('/api/preferences')
def save_preferences(body: dict, user=READ):
    changes = {}
    if 'theme' in body:
        theme = text(body, 'theme', 1, 20)
        if theme not in ('light', 'dark', 'teal', 'system'):
            raise HTTPException(422, '主题无效')
        changes['theme'] = theme
    if 'liquidGlass' in body:
        if type(body['liquidGlass']) is not bool:
            raise HTTPException(422, '液态玻璃开关必须为布尔值')
        changes['liquidGlass'] = body['liquidGlass']
    if 'accentColor' in body:
        accent = body['accentColor']
        if accent is not None and (not isinstance(accent, str) or not re.fullmatch(r'#[0-9a-fA-F]{6}', accent)):
            raise HTTPException(422, '主题强调色必须为六位 HEX 颜色')
        changes['accentColor'] = accent.lower() if accent else None
    if not changes:
        raise HTTPException(422, '请提供需要修改的外观设置')
    with Session.begin() as db:
        begin_sqlite_write(db)
        if db.get_bind().dialect.name != 'sqlite':
            db.execute(select(User.id).where(User.id == user.id).with_for_update()).scalar_one()
        key = 'preferences:' + user.id
        row = db.get(Setting, key)
        value = {**(row.value if row else {}), **changes}
        if row:
            row.value = value
        else:
            db.add(Setting(key=key, value=value))
        if 'theme' in changes:
            audit(db, user, '切换界面主题', changes['theme'])
    return public_preferences(value)

@app.post('/api/logout')
def logout(request: Request, response: Response, user=READ):
    with Session.begin() as db:
        row = db.get(LoginSession, token_hash(request.cookies.get('urban_session', '')))
        if row:
            db.delete(row)
        audit(db, user, '退出系统')
    response.delete_cookie('urban_session')
    return {'ok': True}


@app.post('/api/password')
def change_password(body: dict, response: Response, user=READ):
    if not verify_password(text(body, 'oldPassword', 1, 128), user.password):
        raise HTTPException(403, '原密码错误')
    password = text(body, 'password', 10, 128)
    with Session.begin() as db:
        db.get(User, user.id).password = password_hash(password)
        db.query(LoginSession).filter(LoginSession.user_id == user.id).delete()
        audit(db, user, '修改密码')
    session_cookie(response, user)
    return {'ok': True}


@app.get('/api/users')
def users(user=ADMIN):
    with Session() as db:
        return [user_dict(row) for row in db.scalars(select(User).order_by(User.created_at)).all()]


@app.post('/api/users', status_code=201)
def add_user(body: dict, user=ADMIN):
    role = text(body, 'role', 1, 20)
    if role not in ('admin', 'reviewer', 'operator', 'viewer'):
        raise HTTPException(422, '角色无效')
    with Session.begin() as db:
        username = text(body, 'username', 3, 60)
        if db.scalar(select(User).where(User.username == username)):
            raise HTTPException(409, '账号已存在')
        row = User(id=uid('USR'), username=username, name=text(body, 'name', 1, 80), role=role, password=password_hash(text(body, 'password', 10, 128)))
        db.add(row)
        audit(db, user, '创建账号', username)
        db.flush()
        return user_dict(row)


@app.patch('/api/users/{identifier}')
def modify_user(identifier: str, body: dict, user=ADMIN):
    with Session.begin() as db:
        row = db.get(User, identifier)
        if not row:
            raise HTTPException(404, '账号不存在')
        if identifier == user.id:
            raise HTTPException(409, '不能在此停用或降级当前账号')
        if 'active' in body:
            row.active = bool(body['active'])
        if 'role' in body:
            if body['role'] not in ('admin', 'reviewer', 'operator', 'viewer'):
                raise HTTPException(422, '角色无效')
            row.role = body['role']
        if 'password' in body:
            row.password = password_hash(text(body, 'password', 10, 128))
        db.query(LoginSession).filter(LoginSession.user_id == identifier).delete()
        audit(db, user, '修改账号权限', row.username)
        return user_dict(row)


def public_device(row):
    live = video.status(row.id)
    return {**row.data, 'type': device_types.normalize(row.data.get('type', '固定摄像头')), 'id': row.id, 'online': live['running'], 'stream': live, 'recording': recordings.status(row), 'sourceConfigured': bool(row.source_cipher or row.data.get('asset_id'))}


@app.get('/api/bootstrap')
def bootstrap(compact: bool = False, user=READ):
    with Session() as db:
        events = [] if compact else [case_dict(row) for row in db.scalars(select(Case).where(visible(Case)).order_by(*event_queries.ORDER).limit(5000))]
        devices = [public_device(row) for row in db.scalars(select(Device).where(visible(Device)).order_by(Device.created_at.desc())).all()]
        logs = db.scalars(select(Audit).order_by(Audit.id.desc()).limit(300)).all()
        deliveries = [] if compact else db.scalars(select(Delivery).where(visible(Delivery)).order_by(Delivery.created_at.desc()).limit(300)).all()
        settings = config(db, 'reporting')
        settings['token'] = ''
        pref = db.get(Setting, 'preferences:' + user.id)
        return {'version': 3, 'events': events, 'history_cleanup': user.role == 'admin', 'event_kinds': services.event_kinds(db), 'devices': devices, 'device_sections': device_types.SECTIONS, 'rules': config(db, 'rules'), 'ai': config(db, 'ai'), 'settings': config(db, 'settings'), 'reporting': settings,
                'cloud_ai': cloud.public_config(config(db, 'cloud_ai')) if user.role == 'admin' else {}, 'preferences': public_preferences(pref.value if pref else {}),
                'audit': [{'time': beijing(a.created_at).strftime('%Y-%m-%d %H:%M:%S'), 'action': a.action, 'target': a.target, 'actor': a.actor} for a in logs],
                'deliveries': [{'id': d.id, 'event_id': d.event_id, 'state': d.state, 'attempts': d.attempts, 'error': d.last_error} for d in deliveries], 'map': maps.public(config(db, 'map')), 'user': user_dict(user), 'today': beijing().strftime('%Y-%m-%d')}


@app.get('/api/devices')
def devices(user=READ):
    with Session() as db:
        return [public_device(row) for row in db.scalars(select(Device).where(visible(Device))).all()]


def validate_district(district, previous=None):
    if district not in DISTRICTS and district != previous:
        raise HTTPException(422, '请选择黄山市或芜湖市的区县')


def device_values(body, previous=None):
    values = dict(previous or {})
    for field in ('name', 'location', 'district'):
        values[field] = text(body, field, 1, 120, values.get(field, ''))
    validate_district(values['district'], (previous or {}).get('district'))
    values['type'] = device_types.normalize(text(body, 'type', 1, 40, values.get('type', '固定摄像头')))
    values['vehicle_no'] = text(body, 'vehicle_no', 0, 40, values.get('vehicle_no', ''))
    values['camera_view'] = text(body, 'camera_view', 0, 16, values.get('camera_view', ''))
    if values['camera_view'] not in ('', '全景', '前向', '后向', '左侧', '右侧', '其他'):
        raise HTTPException(422, '视频视角不受支持')
    values['protocol'] = text(body, 'protocol', 1, 40, values.get('protocol', '本地视频'))
    if values['protocol'] not in ('RTSP', 'RTMP', 'HTTP', 'GB/T 28181', 'ONVIF', '本地视频'):
        raise HTTPException(422, '接入协议不受支持')
    for field, bounds in [('latitude', (-90, 90)), ('longitude', (-180, 180))]:
        if body.get(field) is not None:
            values[field] = numeric(body, field, *bounds)
    if 'asset_id' in body:
        values['asset_id'] = text(body, 'asset_id', 0, 80)
    return values


def _asset_reference(db, identifier, kind):
    return db.scalar(select(Asset).where(Asset.id == identifier, Asset.kind == kind).with_for_update())


@app.post('/api/devices', status_code=201)
def add_device(body: dict, user=ADMIN):
    values = device_values(body)
    source = text(body, 'source', 0, 2000)
    if source:
        checked_url(source, ('rtsp', 'rtsps', 'rtmp', 'http', 'https'), credentials=True)
    with Session.begin() as db:
        if values.get('asset_id'):
            begin_sqlite_write(db)
            if not _asset_reference(db, values['asset_id'], 'video'):
                raise HTTPException(422, '关联视频无效')
        row = Device(id=uid('SB'), data=values, source_cipher=encrypt(source))
        db.add(row)
        audit(db, user, '添加设备', row.id)
        db.flush()
        return public_device(row)


@app.patch('/api/devices/{identifier}')
def modify_device(identifier: str, body: dict, user=ADMIN):
    with Session.begin() as db:
        begin_sqlite_write(db)
        row = db.get(Device, identifier)
        if not row:
            raise HTTPException(404, '设备不存在')
        if video.status(identifier)['running']:
            raise HTTPException(409, '请先停止预览再修改设备')
        row.data = device_values({**row.data, **body}, row.data)
        if 'source' in body:
            source = text(body, 'source', 0, 2000)
            if source:
                checked_url(source, ('rtsp', 'rtsps', 'rtmp', 'http', 'https'), credentials=True)
            row.source_cipher = encrypt(source)
        if row.data.get('asset_id') and not _asset_reference(db, row.data['asset_id'], 'video'):
            raise HTTPException(422, '关联视频无效')
        audit(db, user, '修改设备', identifier)
        return public_device(row)


@app.delete('/api/devices/{identifier}')
def delete_device(identifier: str, user=ADMIN):
    with Session.begin() as db:
        begin_sqlite_write(db)
        row = db.scalar(select(Device).where(Device.id == identifier).with_for_update())
        if not row:
            raise HTTPException(404, '设备不存在')
        if db.scalar(select(Device.id).where(Device.id == identifier, visible(Device))) is None:
            return {'ok': True}
        hide(db, Device, identifier)
        audit(db, user, '删除设备', identifier)
    return {'ok': True}


@app.put('/api/devices/{identifier}/recording')
def configure_recording(identifier: str, body: dict, user=ADMIN):
    enabled = body.get('enabled')
    if not isinstance(enabled, bool):
        raise HTTPException(422, '请选择录像状态')
    with Session.begin() as db:
        row = db.get(Device, identifier)
        if not row:
            raise HTTPException(404, '设备不存在')
        if enabled:
            video.source(row)
        if bool(row.data.get('recording_enabled')) != enabled:
            row.data = {**row.data, 'recording_enabled': enabled}
            audit(db, user, '启用录像' if enabled else '停止录像', identifier)
        return recordings.status(row)


@app.get('/api/recordings')
def recording_list(device: str = '', day: date | None = None, user=READ):
    with Session() as db:
        return recordings.search(db, day or beijing().date(), device)


@app.get('/api/recordings/{identifier}/file')
def recording_file(identifier: str, user=READ):
    with Session() as db:
        row = db.get(Recording, identifier)
        if not row:
            raise HTTPException(404, '录像不存在')
        path = (DATA / row.path).resolve()
        if recordings.ROOT.resolve() not in path.parents or not path.is_file():
            raise HTTPException(404, '录像文件不存在')
    return FileResponse(path, media_type='video/mp4')


@app.post('/api/devices/{identifier}/start')
def start_stream(identifier: str, user=WRITE):
    result = video.start(identifier)
    with Session.begin() as db:
        audit(db, user, '启动视频预览', identifier)
    return result


@app.post('/api/devices/{identifier}/stop')
def stop_stream(identifier: str, user=WRITE):
    video.stop(identifier)
    with Session.begin() as db:
        audit(db, user, '停止视频预览', identifier)
    return {'ok': True}


@app.get('/api/devices/{identifier}/stream')
def stream_status(identifier: str, user=READ):
    return video.status(identifier)


@app.get('/api/streams/{identifier}/{filename}')
def stream_file(identifier: str, filename: str, user=READ):
    if not re.fullmatch(r'SB-[a-f0-9]{16}', identifier) or not re.fullmatch(r'(index\.m3u8|seg\d+\.ts)', filename):
        raise HTTPException(404, '视频片段不存在')
    path = DATA / 'streams' / identifier / filename
    if not path.is_file():
        raise HTTPException(404, '视频正在准备')
    return FileResponse(path, media_type='application/vnd.apple.mpegurl' if filename.endswith('.m3u8') else 'video/mp2t')


def record_asset(path, kind, filename):
    hasher = hashlib.sha256()
    with path.open('rb') as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b''):
            hasher.update(block)
    digest = hasher.hexdigest()
    with Session.begin() as db:
        asset = Asset(id=uid('FILE'), kind=kind, path=path.relative_to(DATA).as_posix(), filename=filename, sha256=digest, size=path.stat().st_size)
        db.add(asset)
    return {'id': asset.id, 'url': '/api/assets/' + asset.id, 'filename': filename, 'size': asset.size, 'sha256': digest}


@app.post('/api/devices/{identifier}/snapshot')
def capture(identifier: str, user=WRITE):
    path = video.snapshot(identifier)
    info = record_asset(path, 'image', '现场抓拍.jpg')
    with Session.begin() as db:
        audit(db, user, '视频抓拍', identifier)
    return info


@app.post('/api/uploads/{kind}', status_code=201)
async def upload(kind: str, file: UploadFile = File(...), user=WRITE):
    if kind not in ('image', 'video', 'model') or (kind in ('video', 'model') and user.role != 'admin'):
        raise HTTPException(403, '没有此上传权限')
    extension = Path(file.filename or '').suffix.lower()
    allowed = {'image': {'.jpg', '.jpeg', '.png', '.webp'}, 'video': {'.mp4', '.mkv', '.mov', '.avi', '.ts'}, 'model': {'.pt', '.onnx'}}
    if extension not in allowed[kind]:
        raise HTTPException(422, '文件格式不受支持')
    folder = 'models' if kind == 'model' else 'uploads'
    path = DATA / folder / (uid('upload') + extension)
    limit = {'image': 20, 'video': 1024, 'model': 1024}[kind] * 1024 * 1024
    total = 0
    try:
        with path.open('xb') as handle:
            while chunk := await file.read(1024 * 1024):
                total += len(chunk)
                if total > limit:
                    raise HTTPException(413, '文件超过上传大小限制')
                handle.write(chunk)
        if total == 0:
            raise HTTPException(422, '不能上传空文件')
        if kind == 'video':
            await asyncio.to_thread(video.probe, path)
        if kind == 'image':
            with Image.open(path) as image:
                if image.width * image.height > 40_000_000:
                    raise HTTPException(413, '图片尺寸过大')
                image.verify()
            with Image.open(path) as image:
                image.convert('RGB').save(path.with_suffix('.jpg'), 'JPEG', quality=92)
            if path.suffix != '.jpg':
                path.unlink()
                path = path.with_suffix('.jpg')
        result = record_asset(path, kind, Path(file.filename or 'file').name[:200])
        with Session.begin() as db:
            audit(db, user, '上传' + {'image': '证据', 'video': '视频', 'model': '模型'}[kind], result['id'])
        return result
    except (UnidentifiedImageError, OSError) as exc:
        path.unlink(missing_ok=True)
        raise HTTPException(422, '上传文件无法读取') from exc
    except Exception:
        path.unlink(missing_ok=True)
        raise
    finally:
        await file.close()


@app.get('/api/assets/{identifier}')
def get_asset(identifier: str, user=READ):
    with Session() as db:
        asset = db.get(Asset, identifier)
        if not asset:
            raise HTTPException(404, '文件不存在')
        return FileResponse(asset_path(asset), filename=asset.filename, content_disposition_type='inline' if asset.kind in ('image', 'video') else 'attachment')


def validate_evidence(db, value):
    if not value:
        return ''
    match = re.fullmatch(r'/api/assets/(FILE-[a-f0-9]{16})', value)
    if not match or not _asset_reference(db, match.group(1), 'image'):
        raise HTTPException(422, '证据图片无效')
    return value


@app.post('/api/event-kinds', status_code=201)
def add_event_kind(body: dict, user=ADMIN):
    name = text(body, 'name', 1, 32)
    if not re.fullmatch(r'[\u3400-\u9fffA-Za-z0-9][\u3400-\u9fffA-Za-z0-9 _·（）()/-]*', name):
        raise HTTPException(422, '类别名称包含不支持的字符')
    try:
        with Session.begin() as db:
            if name in services.event_kinds(db):
                raise HTTPException(409, '问题类别已存在')
            db.add(EventKind(name=name))
            audit(db, user, '新增问题类别', name)
    except IntegrityError as exc:
        raise HTTPException(409, '问题类别已存在') from exc
    return {'name': name}


@app.post('/api/events', status_code=201)
def create_event(body: dict, user=WRITE):
    payload = {'type': text(body, 'type', 1, 60), 'location': text(body, 'location', 1, 200), 'district': text(body, 'district', 1, 80), 'device': text(body, 'device', 0, 80), 'note': text(body, 'note', 0, 2000), 'priority': text(body, 'priority', 1, 10, '普通'), 'source': '人工登记', 'confidence': 0}
    validate_district(payload['district'])
    for field, bounds in [('latitude', (-90, 90)), ('longitude', (-180, 180))]:
        if body.get(field) is not None:
            payload[field] = numeric(body, field, *bounds)
    with Session.begin() as db:
        if body.get('evidence'):
            begin_sqlite_write(db)
        payload['evidence'] = validate_evidence(db, text(body, 'evidence', 0, 100))
        row, _ = services.create_case(db, payload, user)
        return case_dict(row)


@app.get('/api/events')
def event_list(
    q: str = Query('', max_length=300), status: str = '', kind: str = '', district: str = '',
    page: int = Query(1, ge=1), size: int = Query(50, ge=1, le=500), focus: str = '',
    view: Literal['all', 'table', 'review', 'dedup', 'upload', 'dashboard', 'map'] = 'all', user=READ,
):
    with Session() as db:
        return event_queries.page_of_events(
            db, view=view, q=q, status=status, kind=kind, district=district,
            page=page, size=size, focus=focus,
        )


@app.get('/api/events/summary')
def event_summary(user=READ):
    with Session() as db:
        return event_queries.summary(db)


@app.get('/api/events/export.csv')
def export_events_csv(q: str = Query('', max_length=300), status: str = '', kind: str = '', district: str = '', user=READ):
    from .reports import safe_cell

    def stream():
        output = io.StringIO()
        writer = csv.writer(output)
        yield '\ufeff'
        writer.writerow(['事件编号', '类型', '区域', '位置', '设备', '发现时间（北京时间）',
                         '置信度', '状态', '责任部门', '说明'])
        yield output.getvalue()
        statement = select(Case).where(*event_queries.filters('table', q, status, kind, district))
        with Session() as db:
            result = db.scalars(statement.order_by(*event_queries.ORDER).execution_options(yield_per=250))
            for batch in result.partitions():
                output.seek(0)
                output.truncate()
                for row in batch:
                    item = case_dict(row)
                    values = [item.get(key) for key in ('id', 'type', 'district', 'location', 'device')]
                    values.extend([f"{item['date']} {item['time']}", f"{item.get('confidence', 0)}%",
                                   item['status'], item.get('department'), item.get('note')])
                    writer.writerow([safe_cell(value) for value in values])
                yield output.getvalue()

    filename = quote('城管事件_' + beijing().date().isoformat() + '.csv')
    return StreamingResponse(stream(), media_type='text/csv', headers={
        'Content-Disposition': f"attachment; filename*=UTF-8''{filename}",
    })


@app.post('/api/events/report-batch')
def report_event_batch(user=REVIEW):
    active_delivery = select(Delivery.id).where(
        Delivery.event_id == Case.id, Delivery.state.in_(('succeeded', 'sending', 'queued', 'retrying')),
    ).exists()
    statement = select(Case.id).where(*event_queries.filters('upload'), ~active_delivery,
                                      func.coalesce(Case.data['reported'].as_boolean(), False).is_(False))
    with Session.begin() as db:
        begin_sqlite_write(db)
        identifiers = db.scalars(statement.execution_options(yield_per=200))
        count = 0
        for identifier in identifiers:
            services.enqueue_delivery(db, identifier, user)
            count += 1
        return {'count': count}


@app.post('/api/events/{identifier}/transition')
def transition_event(identifier: str, body: dict, user=WRITE):
    payload = {'status': text(body, 'status', 1, 20), 'note': text(body, 'note', 0, 2000), 'department': text(body, 'department', 0, 120), 'version': numeric(body, 'version', 1, 10**9), 'priority': text(body, 'priority', 1, 10, '普通')}
    with Session.begin() as db:
        if body.get('evidence'):
            begin_sqlite_write(db)
            payload['evidence'] = validate_evidence(db, body['evidence'])
        return case_dict(services.transition(db, identifier, payload, user))


@app.post('/api/events/{identifier}/report')
def report_event(identifier: str, user=REVIEW):
    with Session.begin() as db:
        begin_sqlite_write(db)
        row = services.enqueue_delivery(db, identifier, user)
        return {'id': row.id, 'state': row.state}


@app.post('/api/deliveries/{identifier}/retry')
def retry_delivery(identifier: str, user=REVIEW):
    with Session.begin() as db:
        row = db.get(Delivery, identifier)
        if not row or row.state not in ['failed', 'retrying']:
            raise HTTPException(409, '当前任务不能重试')
        row.state, row.attempts, row.next_attempt = 'queued', 0, 0
        audit(db, user, '手动重试上报', row.event_id)
    return {'ok': True}


@app.put('/api/config/{key}')
def set_config(key: str, body: dict, user=ADMIN):
    if key not in DEFAULTS:
        raise HTTPException(404, '配置项不存在')
    with Session.begin() as db:
        if key == 'ai' and body.get('model_id'):
            begin_sqlite_write(db)
        previous = config(db, key)
        value = dict(previous)
        if key == 'rules':
            value = {'seconds': numeric(body, 'seconds', 10, 86400), 'meters': numeric(body, 'meters', 1, 1000), 'similarity': numeric(body, 'similarity', .5, 1), 'enabled': bool(body.get('enabled'))}
        elif key == 'ai':
            categories = body.get('categories', [])
            valid_kinds = services.event_kinds(db)
            if not categories or not isinstance(categories, list) or not all(x in valid_kinds for x in categories):
                raise HTTPException(422, '请选择有效的识别场景')
            value.update(confidence=numeric(body, 'confidence', .1, .99), interval=numeric(body, 'interval', 1, 60), categories=categories, enabled=bool(body.get('enabled', previous.get('enabled'))))
            if 'engine' in body:
                if body['engine'] not in ('local', 'cloud'):
                    raise HTTPException(422, '请选择本地或云端识别引擎')
                value['engine'] = body['engine']
            if 'model_id' in body:
                if body['model_id'] and not _asset_reference(db, body['model_id'], 'model'):
                    raise HTTPException(422, '模型文件不存在')
                value['model_id'] = body['model_id']
            if 'class_map' in body:
                mapping = body['class_map']
                if not isinstance(mapping, dict) or len(mapping) > 200 or any(v not in valid_kinds for v in mapping.values()):
                    raise HTTPException(422, '模型类别映射无效')
                value['class_map'] = mapping
        elif key == 'cloud_ai':
            value = cloud.validate(body, previous)
        elif key == 'settings':
            reporting = config(db, 'reporting')
            if body.get('autoReport') and (not reporting.get('enabled') or not reporting.get('url')):
                raise HTTPException(422, '请先配置并启用上报接口，再开启自动上报')
            value.update(name=text(body, 'name', 1, 80), department=text(body, 'department', 1, 80), autoReport=bool(body.get('autoReport')))
        elif key == 'reporting':
            url = text(body, 'url', 0, 2000)
            if url:
                checked_url(url)
            value.update(enabled=bool(body.get('enabled')), url=url, timeout=numeric(body, 'timeout', 2, 60, 15))
            if body.get('token'):
                value['token'] = encrypt(text(body, 'token', 1, 4000))
            if body.get('clearToken'):
                value['token'] = ''
            if value['enabled'] and not url:
                raise HTTPException(422, '启用上报前请填写接口地址')
            if not value['enabled']:
                main_settings = config(db, 'settings')
                main_settings['autoReport'] = False
                db.get(Setting, 'settings').value = main_settings
        elif key == 'map':
            value = maps.validate(body, previous)
        db.get(Setting, key).value = value
        audit(db, user, '更新配置', key)
    return {'ok': True}


@app.get('/api/map/browser')
def map_for_browser(user=READ):
    with Session() as db:
        return maps.browser(config(db, 'map'))


@app.get('/_AMapService/{path:path}')
def proxy_amap(path: str, request: Request, user=READ):
    with Session() as db:
        settings = config(db, 'map')
    return maps.amap_proxy(path, request, settings)


@app.post('/api/cloud/models')
def cloud_models(body: dict, user=ADMIN):
    with Session() as db:
        settings = cloud.validate(body, config(db, 'cloud_ai'))
    try:
        return {'models': cloud.list_models(settings)}
    except cloud.CloudError as exc:
        raise HTTPException(502, str(exc)) from exc


@app.post('/api/cloud/test')
def cloud_test(body: dict, user=ADMIN):
    with Session() as db:
        settings = cloud.validate(body, config(db, 'cloud_ai'))
    try:
        result = cloud.connection_test(settings)
    except cloud.CloudError as exc:
        raise HTTPException(502, str(exc)) from exc
    with Session.begin() as db:
        audit(db, user, '测试云端视觉连接', settings['model'])
    return result


@app.get('/api/models')
def models(user=ADMIN):
    with Session() as db:
        current = config(db, 'ai').get('model_id')
        rows = db.execute(select(Asset, visible(Asset).label('visible')).where(Asset.kind == 'model'))
        return [{'id': asset.id, 'filename': asset.filename, 'size': asset.size, 'removed': not listed}
                for asset, listed in rows if listed or asset.id == current]


@app.post('/api/detection/{device_id}/start')
def start_detection(device_id: str, body: dict, user=ADMIN):
    from .detection import start
    return start(device_id, user, body.get('model_id'))


@app.post('/api/detection/{job_id}/stop')
def stop_detection(job_id: str, user=ADMIN):
    from .detection import stop
    stop(job_id)
    return {'ok': True}


@app.get('/api/detection')
def detection_jobs(user=READ):
    with Session() as db:
        return [{'id': row.id, 'device_id': row.device_id, 'state': row.state, **row.data} for row in db.scalars(select(DetectionJob).where(visible(DetectionJob)).order_by(DetectionJob.created_at.desc()).limit(100)).all()]


@app.get('/api/system')
def system(user=ADMIN):
    import importlib.util
    return {
        'ffmpeg': shutil.which('ffmpeg') is not None or bool(os.environ.get('URBAN_FFMPEG')),
        'aiRuntime': bool(importlib.util.find_spec('ultralytics')),
        'database': 'SQLite' if storage.DB_URL.startswith('sqlite:') else 'SQL',
        'version': '3.2.0', 'storageItems': True, **storage.summary(),
    }


@app.put('/api/storage')
def configure_storage(body: dict, user=ADMIN):
    policy = storage.validate_policy(body)
    return storage.save_policy(policy, user)


@app.get('/api/storage/cleanup')
def preview_storage_cleanup(user=ADMIN):
    return storage.preview_cleanup()


@app.post('/api/storage/cleanup')
def clean_storage(body: dict, user=ADMIN):
    return storage.run_manual_cleanup(body, user)


@app.get('/api/storage/items/{group}/cleanup')
def preview_storage_item_cleanup(group: str, q: str = Query('', max_length=200), offset: int = Query(0, ge=0), user=ADMIN):
    return storage_items.preview(group, user, q, offset)


@app.post('/api/storage/items/cleanup')
def clean_storage_item(body: dict, user=ADMIN):
    return storage_items.apply(body, user)


@app.post('/api/history/cleanup/preview')
def preview_history_cleanup(body: history.PreviewRequest, user=ADMIN):
    return history.preview(body, user)


@app.post('/api/history/cleanup')
def clear_history(body: history.CleanupRequest, user=ADMIN):
    return history.apply(body, user)


@app.get('/api/reports/{filename}')
def report_download(filename: str, user=READ):
    from .reports import daily_pdf, events_workbook
    with Session() as db:
        statement = select(Case).where(visible(Case)).order_by(*event_queries.ORDER)
        if filename == 'events.xlsx':
            rows = db.scalars(statement.execution_options(yield_per=250))
            data, mime = events_workbook(rows), 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
        elif filename == 'daily.pdf':
            summary = event_queries.summary(db)
            begin, end = event_queries.utc_day_range()
            today = db.scalars(statement.where(Case.created_at >= begin, Case.created_at < end)).all()
            data, mime = daily_pdf(today, config(db, 'settings')['department'], summary), 'application/pdf'
        else:
            raise HTTPException(404, '报表不存在')
        audit(db, user, '导出报表', filename)
        db.commit()
    return Response(data, media_type=mime, headers={'Content-Disposition': f'attachment; filename="{filename}"'})


@app.get('/api/backup')
def backup(user=ADMIN):
    with storage.lock:
        return _create_backup(user)


def _create_backup(user):
    filename = 'urban-backup-' + beijing().strftime('%Y%m%d-%H%M%S') + '.zip'
    output = DATA / 'backups' / filename
    db_copy = DATA / 'backups' / (uid('db') + '.sqlite')
    try:
        with closing(sqlite3.connect(DATA / 'urban.db')) as source_db, closing(sqlite3.connect(db_copy)) as target:
            source_db.backup(target)
        with zipfile.ZipFile(output, 'w', zipfile.ZIP_DEFLATED) as archive:
            archive.write(db_copy, 'urban.db')
            archive.write(DATA / 'secret.key', 'secret.key')
            for folder in ('uploads', 'evidence', 'models'):
                for path in (DATA / folder).rglob('*'):
                    if path.is_file():
                        archive.write(path, path.relative_to(DATA).as_posix())
        with Session.begin() as db:
            audit(db, user, '创建数据备份', filename)
        return FileResponse(output, filename=filename)
    finally:
        db_copy.unlink(missing_ok=True)


@app.get('/')
@app.get('/index.html')
def index():
    html = (ROOT / 'dist' / 'index.html').read_text('utf-8')
    html = html.replace('<head>', '<head><script>window.URBAN_LOCAL=true;</script>')
    return HTMLResponse(html, headers={'Cache-Control': 'no-store'})


@app.get('/api/{unknown:path}')
def unknown_api(unknown: str):
    raise HTTPException(404, '接口不存在')


mimetypes.add_type('image/svg+xml', '.svg')
app.mount('/', StaticFiles(directory=ROOT / 'dist'), name='frontend')
