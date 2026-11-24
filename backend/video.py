import atexit
import json
import os
import shutil
import subprocess
import threading
import time
from pathlib import Path

from fastapi import HTTPException

from .security import decrypt
from .store import Asset, DATA, Device, Session, asset_path, now

processes = {}
lock = threading.RLock()


def ffmpeg_binary():
    value = os.environ.get('URBAN_FFMPEG') or shutil.which('ffmpeg')
    if not value:
        raise HTTPException(503, '未找到 FFmpeg，请配置视频服务')
    return value


def run_tool(args, timeout=30):
    return subprocess.run(args, capture_output=True, timeout=timeout, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))


def probe(path):
    exe = Path(ffmpeg_binary()).with_name('ffprobe.exe' if os.name == 'nt' else 'ffprobe')
    result = run_tool([str(exe), '-v', 'error', '-show_format', '-show_streams', '-of', 'json', str(path)])
    if result.returncode:
        raise HTTPException(422, '无法读取视频，请上传有效的视频文件')
    data = json.loads(result.stdout)
    if not any(s.get('codec_type') == 'video' for s in data.get('streams', [])):
        raise HTTPException(422, '文件不包含视频轨道')
    return data


def source(device):
    data = device.data
    if data.get('asset_id'):
        with Session() as db:
            asset = db.get(Asset, data['asset_id'])
            if not asset or asset.kind != 'video':
                raise HTTPException(404, '设备关联的视频不存在')
            return str(asset_path(asset)), True
    value = decrypt(device.source_cipher)
    if not value:
        raise HTTPException(409, '请先配置视频源')
    return value, False


def start(identifier):
    with lock:
        if identifier in processes and processes[identifier].poll() is None:
            return status(identifier)
        with Session() as db:
            device = db.get(Device, identifier)
            if not device:
                raise HTTPException(404, '设备不存在')
            value, is_file = source(device)
        folder = DATA / 'streams' / identifier
        folder.mkdir(exist_ok=True)
        # Device identifiers are server-generated and validated. Only this device's
        # transient segment files are removed; source/evidence files are untouched.
        for path in folder.iterdir():
            if path.is_file() and path.suffix in ('.ts', '.m3u8', '.tmp'):
                path.unlink(missing_ok=True)
        cmd = [ffmpeg_binary(), '-hide_banner', '-loglevel', 'error', '-nostdin']
        if is_file:
            cmd += ['-re', '-stream_loop', '-1']
        elif value.lower().startswith(('rtsp:', 'rtsps:')):
            cmd += ['-rtsp_transport', 'tcp', '-timeout', '10000000']
        else:
            cmd += ['-rw_timeout', '10000000']
        cmd += ['-i', value, '-map', '0:v:0', '-an', '-vf', r'scale=trunc(min(1280\,iw)/2)*2:-2', '-c:v', 'libx264', '-preset', 'veryfast', '-tune', 'zerolatency', '-pix_fmt', 'yuv420p', '-r', '15', '-g', '30', '-sc_threshold', '0', '-threads', '2', '-f', 'hls', '-hls_time', '2', '-hls_list_size', '5', '-hls_delete_threshold', '2', '-hls_flags', 'delete_segments+independent_segments+temp_file', '-hls_segment_filename', str(folder / 'seg%06d.ts'), str(folder / 'index.m3u8')]
        proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        processes[identifier] = proc
    return status(identifier)


def stop(identifier):
    with lock:
        proc = processes.pop(identifier, None)
        if proc and proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=3)


def status(identifier):
    proc = processes.get(identifier)
    running = bool(proc and proc.poll() is None)
    playlist = DATA / 'streams' / identifier / 'index.m3u8'
    ready = running and playlist.exists() and time.time() - playlist.stat().st_mtime < 20
    return {'running': running, 'ready': ready, 'url': f'/api/streams/{identifier}/index.m3u8' if ready else None, 'state': 'playing' if ready else 'starting' if running else 'stopped'}


def snapshot(identifier):
    with Session() as db:
        device = db.get(Device, identifier)
        if not device:
            raise HTTPException(404, '设备不存在')
        value, is_file = source(device)
    cmd = [ffmpeg_binary(), '-hide_banner', '-loglevel', 'error', '-nostdin', '-y']
    # Reuse the local HLS output when available to avoid opening a second RTSP session.
    if status(identifier)['ready']:
        value = str(DATA / 'streams' / identifier / 'index.m3u8')
    elif not is_file and value.lower().startswith(('rtsp:', 'rtsps:')):
        cmd += ['-rtsp_transport', 'tcp', '-timeout', '10000000']
    from .store import uid
    output = DATA / 'evidence' / (uid('capture') + '.jpg')
    cmd += ['-i', value, '-frames:v', '1', '-q:v', '3', '-threads', '1', str(output)]
    try:
        result = run_tool(cmd, 25)
    except subprocess.TimeoutExpired:
        raise HTTPException(504, '视频抓拍超时')
    if result.returncode or not output.exists():
        output.unlink(missing_ok=True)
        raise HTTPException(502, '视频抓拍失败，请检查视频源')
    return output


def shutdown():
    for identifier in list(processes):
        stop(identifier)


atexit.register(shutdown)
