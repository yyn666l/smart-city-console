"""Continuous, independently playable archives from configured video sources."""
import atexit
import csv
import json
import logging
import math
import re
import shutil
import subprocess
import threading
import time
from dataclasses import dataclass
from datetime import datetime, time as day_time, timedelta, timezone
from pathlib import Path

from sqlalchemy import select

from . import video
from .store import DATA, Device, Recording, Session, uid, visible

ROOT = DATA / 'recordings'
SEGMENT_SECONDS = 120
MIN_FREE_BYTES = 512 * 1024**2
MAX_RECORDERS = 4
RETRY_SECONDS = 10
BEIJING = timezone(timedelta(hours=8))
log = logging.getLogger(__name__)
lock = threading.RLock()
active = {}
retry_at = {}
errors = {}


@dataclass
class Run:
    folder: Path
    device: str
    name: str
    vehicle: str
    view: str
    source_key: tuple = ()
    process: subprocess.Popen | None = None
    cursor: int = 0
    last_data: float = 0
    receiving: bool = False


def _source_key(device):
    return (device.source_cipher, device.data.get('asset_id'), device.data['name'],
            device.data.get('vehicle_no', ''), device.data.get('camera_view', ''))


def _start(device):
    value, is_file = video.source(device)
    folder = ROOT / device.id / uid('REC')
    folder.mkdir(parents=True)
    run = Run(folder, device.id, device.data['name'], device.data.get('vehicle_no', ''),
              device.data.get('camera_view', ''), _source_key(device), last_data=time.monotonic())
    (folder / 'source.json').write_text(json.dumps({
        'name': run.name, 'vehicle': run.vehicle, 'view': run.view,
    }, ensure_ascii=False), encoding='utf-8')
    command = [video.ffmpeg_binary(), '-hide_banner', '-loglevel', 'error',
               '-nostats', '-stats_period', '2', '-progress', 'pipe:1']
    if is_file:
        command += ['-re', '-stream_loop', '-1']
    elif value.lower().startswith(('rtsp:', 'rtsps:')):
        command += ['-rtsp_transport', 'tcp', '-timeout', '10000000']
    else:
        command += ['-rw_timeout', '10000000']
    command += [
        '-i', value, '-map', '0:v:0', '-an',
        '-vf', 'scale=trunc(iw/2)*2:trunc(ih/2)*2', '-pix_fmt', 'yuv420p',
        '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '23', '-threads', '2',
        '-force_key_frames', f'expr:gte(t,n_forced*{SEGMENT_SECONDS})',
        '-f', 'segment', '-segment_time', str(SEGMENT_SECONDS), '-reset_timestamps', '1',
        '-segment_format', 'mp4', '-segment_list_type', 'csv', '-segment_list_size', '0',
        '-segment_list', 'segments.csv', 'clip-%06d.mp4',
    ]
    run.process = subprocess.Popen(command, cwd=folder, stdin=subprocess.PIPE,
                                   stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                   creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    threading.Thread(target=_read_progress, args=(run,), daemon=True).start()
    return run


def _read_progress(run):
    last_position = 0
    with run.process.stdout as progress:
        for line in progress:
            field, _, value = line.partition(b'=')
            if field == b'out_time_us' and value.strip().isdigit():
                position = int(value)
                if position > last_position:
                    run.last_data = time.monotonic()
                    run.receiving = True
                    last_position = position


def _index(run):
    index = run.folder / 'segments.csv'
    if not index.is_file():
        return
    with index.open('rb') as stream:
        stream.seek(run.cursor)
        data = stream.read()
    size = data.rfind(b'\n') + 1
    if not size:
        return
    rows = []
    for name, start, end in csv.reader(data[:size].decode('ascii').splitlines()):
        if not re.fullmatch(r'clip-[0-9]+\.mp4', name):
            continue
        duration = float(end) - float(start)
        if not math.isfinite(duration) or duration <= 0:
            continue
        clip = run.folder / name
        if not clip.is_file():
            continue
        info = clip.stat()
        if info.st_size:
            rows.append((clip.relative_to(DATA).as_posix(), info.st_mtime, duration, info.st_size))
    if rows:
        with Session.begin() as db:
            # Index each finalized file once, including during restart recovery.
            prefix = run.folder.relative_to(DATA).as_posix() + '/%'
            known = set(db.scalars(select(Recording.path).where(Recording.path.like(prefix))))
            for path, ended, duration, size_bytes in rows:
                if path not in known:
                    db.add(Recording(id=uid('VOD'), device_id=run.device, device_name=run.name,
                                     vehicle_no=run.vehicle, camera_view=run.view, path=path,
                                     started_at=ended - duration, ended_at=ended, size=size_bytes))
                    known.add(path)
    run.cursor += size


def recover():
    with lock:
        ROOT.mkdir(parents=True, exist_ok=True)
        for index in ROOT.glob('SB-*/REC-*/segments.csv'):
            folder = index.parent
            if not re.fullmatch(r'SB-[a-f0-9]{16}', folder.parent.name):
                continue
            try:
                metadata = json.loads((folder / 'source.json').read_text(encoding='utf-8'))
                run = Run(folder, folder.parent.name, metadata['name'], metadata['vehicle'], metadata['view'])
                _index(run)
            except (OSError, ValueError, KeyError, TypeError):
                log.warning('无法恢复录像索引 %s', folder.name)


def _finish(run):
    process = run.process
    if process and process.poll() is None:
        try:
            process.stdin.write(b'q\n')
            process.stdin.flush()
        except OSError:
            pass
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=3)
    if process and process.stdin:
        process.stdin.close()
    _index(run)


def _watch(run, clock):
    _index(run)
    return clock - run.last_data < 45


def tick():
    with lock:
        ROOT.mkdir(parents=True, exist_ok=True)
        with Session() as db:
            enabled = {row.id: row for row in db.scalars(select(Device)) if row.data.get('recording_enabled')}
        clock = time.monotonic()
        space = shutil.disk_usage(ROOT).free >= MIN_FREE_BYTES
        for identifier, run in list(active.items()):
            device = enabled.get(identifier)
            if device and space and run.source_key == _source_key(device) and run.process.poll() is None and _watch(run, clock):
                continue
            _finish(run)
            active.pop(identifier)
            if device:
                retry_at[identifier] = clock + RETRY_SECONDS
                errors[identifier] = '录像存储空间不足' if not space else '视频源中断，等待重连'
        for identifier in set(errors) - enabled.keys():
            errors.pop(identifier, None)
            retry_at.pop(identifier, None)
        for identifier, device in enabled.items():
            if identifier in active:
                continue
            if not space:
                errors[identifier] = '录像存储空间不足'
                continue
            if len(active) >= MAX_RECORDERS:
                errors[identifier] = '录像通道已满'
                continue
            if clock < retry_at.get(identifier, 0):
                continue
            try:
                active[identifier] = _start(device)
                errors.pop(identifier, None)
                retry_at.pop(identifier, None)
            except Exception:
                errors[identifier] = '无法启动录像，等待重连'
                retry_at[identifier] = clock + RETRY_SECONDS


def status(device):
    enabled = bool(device.data.get('recording_enabled'))
    run = active.get(device.id)
    error = errors.get(device.id, '') if enabled else ''
    if not enabled:
        state = 'stopping' if run else 'off'
    elif run:
        state = 'recording' if run.receiving else 'starting'
    else:
        state = 'retrying' if error else 'starting'
    return {'enabled': enabled, 'state': state, 'error': error}


def search(db, day, identifier):
    begin = datetime.combine(day, day_time.min, BEIJING).timestamp()
    end = begin + 86400
    sources = {}
    for device_id, name, vehicle, view in db.execute(select(
            Recording.device_id, Recording.device_name, Recording.vehicle_no, Recording.camera_view).distinct()):
        sources[device_id] = {'id': device_id, 'name': name, 'vehicle_no': vehicle, 'camera_view': view}
    for device in db.scalars(select(Device).where(visible(Device)).order_by(Device.created_at.desc())):
        sources[device.id] = {'id': device.id, 'name': device.data['name'],
                              'vehicle_no': device.data.get('vehicle_no', ''),
                              'camera_view': device.data.get('camera_view', '')}
    identifier = identifier or next(iter(sources), '')
    clips = db.scalars(select(Recording).where(
        Recording.device_id == identifier, Recording.ended_at > begin, Recording.started_at < end,
    ).order_by(Recording.started_at, Recording.id)).all()
    return {'sources': list(sources.values()), 'device': identifier, 'day': day.isoformat(), 'clips': [
        {'id': clip.id, 'start': clip.started_at, 'end': clip.ended_at, 'size': clip.size,
         'url': '/api/recordings/' + clip.id + '/file'} for clip in clips
    ]}


def shutdown():
    with lock:
        for identifier, run in list(active.items()):
            try:
                _finish(run)
            except Exception:
                log.exception('关闭录像失败 %s', identifier)
            finally:
                active.pop(identifier, None)
        errors.clear()
        retry_at.clear()


atexit.register(shutdown)
