import re
import shutil
import stat
import threading
import time
import zipfile
from pathlib import Path

from fastapi import HTTPException
from sqlalchemy import delete, select

from .store import DATA, DB_URL, Recording, Session, Setting, audit

DAY = 86400
POLICY_KEY = 'storage_cleanup'
DEFAULT_POLICY = {
    'recordings': True, 'recording_days': 31,
    'backups': True, 'backup_days': 30, 'automatic': False,
}
RECORDING_NAME = re.compile(r'recordings/SB-[a-f0-9]{16}/REC-[a-f0-9]{16}/clip-[0-9]+\.mp4')
BACKUP_NAME = re.compile(r'urban-backup-[0-9]{8}-[0-9]{6}\.zip')
lock = threading.Lock()


def _settings(db):
    row = db.get(Setting, POLICY_KEY)
    value = row.value if row else {}
    return {**DEFAULT_POLICY, **value}


def _policy(settings):
    return {key: settings[key] for key in DEFAULT_POLICY}


def validate_policy(body):
    for key in ('recordings', 'backups', 'automatic'):
        if type(body.get(key)) is not bool:
            raise HTTPException(422, '请选择清理范围和定期清理状态')
    for key, label in (('recording_days', '录像'), ('backup_days', '备份')):
        days = body.get(key)
        if type(days) is not int or not 1 <= days <= 3650:
            raise HTTPException(422, f'{label}保留天数须在 1 到 3650 天之间')
    if body['automatic'] and not (body['recordings'] or body['backups']):
        raise HTTPException(422, '开启定期清理前，请选择清理范围')
    return _policy(body)


def save_policy(policy, user):
    with lock, Session.begin() as db:
        row = db.get(Setting, POLICY_KEY)
        previous = _settings(db)
        if policy != _policy(previous):
            value = {**policy, 'last_run': previous.get('last_run', 0), 'last_auto': 0}
            if row:
                row.value = value
            else:
                db.add(Setting(key=POLICY_KEY, value=value))
            audit(db, user, '更新存储清理设置', '', policy)
    return policy


def _file_info(path):
    try:
        info = path.lstat()
        if stat.S_ISREG(info.st_mode) and path.resolve() == path:
            return info
    except OSError:
        return None


def summary():
    totals = dict.fromkeys(('database', 'recordings', 'uploads', 'evidence', 'models', 'backups', 'streams', 'other'), 0)
    database = None
    if DB_URL.startswith('sqlite:///'):
        path = Path(DB_URL.removeprefix('sqlite:///').split('?', 1)[0]).resolve()
        if path.is_relative_to(DATA):
            database = path
    database_files = {database.with_name(database.name + suffix) for suffix in ('', '-wal', '-shm')} if database else set()
    for path in DATA.rglob('*'):
        try:
            info = path.lstat()
        except OSError:
            continue
        if stat.S_ISREG(info.st_mode):
            folder = path.relative_to(DATA).parts[0]
            key = 'database' if path in database_files else folder if folder in totals else 'other'
            totals[key] += info.st_size
    space = shutil.disk_usage(DATA)
    with Session() as db:
        settings = _settings(db)
    return {
        'storageBytes': sum(totals.values()),
        'storage': {'bytesByType': totals, 'freeBytes': space.free, 'totalBytes': space.total,
                    'policy': _policy(settings), 'lastCleanup': settings.get('last_run', 0)},
    }


def _valid_backup(path):
    try:
        with zipfile.ZipFile(path) as archive:
            return {'urban.db', 'secret.key'}.issubset(archive.namelist())
    except (OSError, ValueError, zipfile.BadZipFile):
        return False


def _candidates(policy, at):
    recordings = []
    if policy['recordings']:
        with Session() as db:
            cutoff = at - policy['recording_days'] * DAY
            rows = db.execute(select(Recording.id, Recording.path).where(Recording.ended_at < cutoff))
            for identifier, name in rows:
                if not RECORDING_NAME.fullmatch(name):
                    continue
                path = DATA / name
                info = _file_info(path)
                if info is not None and info.st_mtime < cutoff:
                    recordings.append((path, info.st_size, identifier))
                elif path.resolve() == path and not path.exists() and not path.is_symlink():
                    # A previous cleanup can remove the file before the database commit.
                    recordings.append((None, 0, identifier))
    backups = []
    if policy['backups']:
        candidates = []
        for path in (DATA / 'backups').glob('urban-backup-*.zip'):
            if BACKUP_NAME.fullmatch(path.name) and (info := _file_info(path)) is not None:
                candidates.append((path, info))
        candidates.sort(key=lambda item: (item[1].st_mtime, item[0].name), reverse=True)
        latest = next((path for path, _ in candidates if _valid_backup(path)), None)
        if latest is not None:
            cutoff = at - policy['backup_days'] * DAY
            backups = [(path, info.st_size, None) for path, info in candidates
                       if path != latest and info.st_mtime < cutoff]
    return {'recordings': recordings, 'backups': backups}


def _counts(candidates):
    return {key: {'count': len(items), 'bytes': sum(item[1] for item in items)}
            for key, items in candidates.items()}


def preview_cleanup():
    with lock, Session() as db:
        policy = _policy(_settings(db))
        at = time.time()
        return {'at': at, 'policy': policy, 'items': _counts(_candidates(policy, at))}


def _apply(settings, at, user, automatic):
    removed = {'recordings': [], 'backups': []}
    skipped = 0
    for key, items in _candidates(settings, at).items():
        for path, size, identifier in items:
            try:
                if path is not None:
                    path.unlink(missing_ok=True)
            except OSError:
                skipped += 1
                continue
            removed[key].append((path, size, identifier))
    counts = _counts(removed)
    ids = [identifier for _, _, identifier in removed['recordings']]
    with Session.begin() as db:
        for start in range(0, len(ids), 500):
            db.execute(delete(Recording).where(Recording.id.in_(ids[start:start + 500])))
        if automatic and not skipped and not any(item['count'] for item in counts.values()):
            mark_cleanup(db, settings, user, None, automatic)
        else:
            mark_cleanup(db, settings, user, {**counts, 'skipped': skipped}, automatic)
    return {'items': counts, 'skipped': skipped}


def mark_cleanup(db, settings, user, details, automatic, target=''):
    value = {**settings, 'last_run': time.time()}
    if automatic:
        value['last_auto'] = value['last_run']
    row = db.get(Setting, POLICY_KEY)
    if row:
        row.value = value
    else:
        db.add(Setting(key=POLICY_KEY, value=value))
    if details is not None:
        audit(db, user, '定期清理存储' if automatic else '手动清理存储', target, details)


def run_manual_cleanup(body, user):
    with lock:
        with Session() as db:
            settings = _settings(db)
        at = body.get('at')
        current = time.time()
        if (type(at) not in (int, float) or not current - 900 <= at <= current
                or body.get('policy') != _policy(settings)):
            raise HTTPException(409, '清理预览已过期，请重新预览')
        return _apply(settings, at, user, automatic=False)


def run_scheduled_cleanup():
    with lock:
        with Session() as db:
            settings = _settings(db)
        current = time.time()
        if settings['automatic'] and current >= settings.get('last_auto', 0) + DAY:
            _apply(settings, current, '存储服务', automatic=True)
