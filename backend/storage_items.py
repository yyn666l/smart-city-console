from contextlib import ExitStack
from dataclasses import dataclass, replace
from hashlib import sha256
import json
from pathlib import Path, PurePosixPath
import re

from cryptography.fernet import InvalidToken
from fastapi import HTTPException
from sqlalchemy import func, select

from . import detection, recordings, storage, video
from .security import cipher
from .store import Asset, Case, Device, Recording, RemovedItem, Session, begin_sqlite_write, config, hide

ITEMS = ('recordings', 'uploads', 'evidence', 'models', 'backups', 'streams', 'other')
ASSET_KINDS = {'uploads': ('video', 'image'), 'evidence': ('image',), 'models': ('model',)}
PREVIEW_TTL = 900
ASSET_URL = re.compile(r'/api/assets/(FILE-[a-f0-9]{16})')
STREAM_NAME = re.compile(r'index\.m3u8(?:\.tmp)?|seg[0-9]+\.ts(?:\.tmp)?')
DEVICE_ID = re.compile(r'SB-[a-f0-9]{16}')


@dataclass(frozen=True)
class Item:
    path: Path | None
    name: str
    size: int
    modified: int = 0
    row_id: str | None = None
    retained: bool = False


def _hold_runtime(group, stack):
    if group in ('streams', 'uploads'):
        stack.enter_context(video.lock)
    if group == 'uploads':
        stack.enter_context(recordings.lock)
    if group in ('models', 'uploads'):
        stack.enter_context(detection.guard)


def _item(path, name=None, row_id=None):
    info = storage._file_info(path)
    if info is not None:
        return Item(path, name or path.name, info.st_size, info.st_mtime_ns, row_id)
    if row_id and path.resolve() == path and not path.exists() and not path.is_symlink():
        return Item(None, name or path.name, 0, row_id=row_id)


def _asset_items(db, group, locking):
    assets = select(Asset).where(Asset.kind.in_(ASSET_KINDS[group]),
                                  Asset.path.like(group + '/%')).order_by(Asset.id)
    if locking:
        assets = assets.with_for_update()
    assets = list(db.scalars(assets))
    removed = set(db.scalars(select(RemovedItem.identifier).where(RemovedItem.scope == 'assets')))
    if not assets:
        return []

    protected = set()
    active_paths = set()
    if group in ('uploads', 'models'):
        for task in detection.running.values():
            protected.update(task.get('asset_ids', ()))
    if group == 'uploads':
        protected.update(value.get('asset_id') for value in db.scalars(select(Device.data)))
        processes = list(video.processes.values())
        processes += [run.process for run in recordings.active.values() if run.process]
        active_paths.update(str(proc.args[proc.args.index('-i') + 1])
                            for proc in processes if proc.poll() is None and '-i' in proc.args)
    if group != 'models':
        for data in db.scalars(select(Case.data)):
            protected.update(ASSET_URL.findall(json.dumps(data, ensure_ascii=False)))
    else:
        protected.add(config(db, 'ai').get('model_id'))
    shared = set(db.scalars(select(Asset.path).group_by(Asset.path).having(func.count() > 1)))

    items = []
    for asset in assets:
        parts = PurePosixPath(asset.path).parts
        if (len(parts) != 2 or parts[0] != group or parts[1] == '..' or '\\' in parts[1]
):
            continue
        path = storage.DATA.joinpath(*parts)
        if path.parent != storage.DATA / group or ':' in path.name:
            continue
        item = _item(path, asset.filename, asset.id)
        retained = asset.id in protected or asset.path in shared or str(path) in active_paths
        if item and (not retained or asset.id not in removed):
            items.append(replace(item, retained=retained))
    return items


def _items(db, group, *, locking=False):
    if group == 'recordings':
        rows = db.execute(select(Recording.id, Recording.path))
        return [item for identifier, path in rows if storage.RECORDING_NAME.fullmatch(path)
                and (item := _item(storage.DATA / path, row_id=identifier))]
    if group == 'backups':
        return [item for path in (storage.DATA / group).iterdir() if (item := _item(path))]
    if group in ASSET_KINDS:
        return _asset_items(db, group, locking)
    if group == 'streams':
        active = {identifier for identifier, process in video.processes.items() if process.poll() is None}
        removed = set(db.scalars(select(RemovedItem.identifier).where(RemovedItem.scope == 'storage_file')))
        items = []
        for path in (storage.DATA / group).glob('*/*'):
            if not DEVICE_ID.fullmatch(path.parent.name) or not STREAM_NAME.fullmatch(path.name):
                continue
            item = _item(path)
            if item:
                retained = path.parent.name in active
                if not retained or _key(item) not in removed:
                    items.append(replace(item, retained=retained))
        return items
    logs = (storage.DATA / name for name in ('server.stdout.log', 'server.stderr.log'))
    return [item for path in logs if (item := _item(path))]


def _key(item):
    path = item.path.relative_to(storage.DATA).as_posix() if item.path else ''
    return sha256(json.dumps([path, item.row_id]).encode()).hexdigest()[:24]


def _matching(db, group, query, *, locking=False):
    return [item for item in _items(db, group, locking=locking) if query in item.name.casefold()]


def _digest(items):
    identity = sorted((_key(item), item.retained,
                       0 if item.retained else item.size, 0 if item.retained else item.modified) for item in items)
    return sha256(json.dumps(identity, separators=(',', ':')).encode()).hexdigest()


def _token(group, user, query, items, selected=None):
    selection = [item for item in items if selected is None or _key(item) == selected]
    payload = {'purpose': 'storage_item', 'group': group, 'user': user.id, 'query': query,
               'selected': selected, 'digest': _digest(selection)}
    return cipher.encrypt(json.dumps(payload).encode()).decode()


def preview(group, user, query='', offset=0):
    if group not in ITEMS:
        raise HTTPException(422, '请选择有效的存储项目')
    query = query.strip().casefold()
    with storage.lock, ExitStack() as stack, Session() as db:
        _hold_runtime(group, stack)
        items = sorted(_matching(db, group, query), key=lambda item: (-item.size, item.name))
    return {
        'group': group, 'query': query, 'offset': offset, 'count': len(items),
        'retained': sum(item.retained for item in items),
        'bytes': sum(item.size for item in items if not item.retained),
        'files': [{'name': item.name, 'bytes': item.size, 'retained': item.retained,
                   'preview_token': _token(group, user, query, [item], _key(item))} for item in items[offset:offset + 30]],
        'preview_token': _token(group, user, query, items) if items else None,
    }


def apply(body, user):
    token = body.get('preview_token')
    if not isinstance(token, str) or not 0 < len(token) <= 2048:
        raise HTTPException(422, '请先预览清理')
    try:
        payload = json.loads(cipher.decrypt(token.encode('ascii'), ttl=PREVIEW_TTL))
    except (InvalidToken, ValueError):
        raise HTTPException(409, '清理预览已失效，请重新预览') from None
    if not isinstance(payload, dict) or payload.get('purpose') != 'storage_item':
        raise HTTPException(409, '清理预览已失效，请重新预览')
    if payload['user'] != user.id:
        raise HTTPException(403, '请使用当前账号重新预览')
    group = payload['group']
    with storage.lock, ExitStack() as stack, Session.begin() as db:
        _hold_runtime(group, stack)
        begin_sqlite_write(db)
        items = _matching(db, group, payload.get('query', ''), locking=True)
        selected = payload.get('selected')
        if selected:
            items = [item for item in items if _key(item) == selected]
        if payload['digest'] != _digest(items):
            raise HTTPException(409, '文件状态已变化，请重新预览')
        removed, skipped, freed, retained = 0, 0, 0, 0
        for item in items:
            if item.retained:
                if item.row_id:
                    hide(db, Asset, item.row_id)
                elif not db.get(RemovedItem, ('storage_file', _key(item))):
                    db.add(RemovedItem(scope='storage_file', identifier=_key(item)))
                removed += 1
                retained += 1
                continue
            try:
                if item.path is not None:
                    item.path.unlink()
            except OSError:
                skipped += 1
                continue
            if item.row_id:
                model = Recording if group == 'recordings' else Asset
                row = db.get(model, item.row_id)
                if row is not None:
                    db.delete(row)
                marker = db.get(RemovedItem, (model.__tablename__, item.row_id))
            else:
                marker = db.get(RemovedItem, ('storage_file', _key(item)))
            if marker:
                db.delete(marker)
            removed += 1
            freed += item.size
        result = {'group': group, 'count': removed, 'bytes': freed, 'skipped': skipped, 'retained': retained}
        storage.mark_cleanup(db, storage._settings(db), user, result, automatic=False, target=group)
    return result
