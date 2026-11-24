"""Local YOLO inference. No automatic model download or fabricated city labels."""
import hashlib
import threading
import time

from fastapi import HTTPException

from . import services, video, cloud
from .store import Asset, DATA, DetectionJob, Device, Session, asset_path, audit, config, now, uid

running = {}
guard = threading.RLock()


def start(device_id, user, model_id=None):
    with guard, Session.begin() as db:
        device = db.get(Device, device_id)
        if not device:
            raise HTTPException(404, '设备不存在')
        settings = config(db, 'ai')
        mode = 'local' if model_id else settings.get('engine', 'local')
        cloud_settings = config(db, 'cloud_ai')
        model = None
        if mode == 'cloud':
            cloud.require_config(cloud_settings, require_consent=True)
        else:
            model = db.get(Asset, model_id or settings.get('model_id'))
            if not model or model.kind != 'model':
                raise HTTPException(409, '请先上传并选择识别模型')
            if not settings.get('class_map'):
                raise HTTPException(409, '请先配置模型类别与事件类型的对应关系')
        if any(item['device'] == device_id for item in running.values()):
            raise HTTPException(409, '此设备已有运行中的识别任务')
        if len(running) >= 2:
            raise HTTPException(409, '当前最多同时运行两个识别任务')
        value, is_file = video.source(device)
        row = DetectionJob(id=uid('AI'), device_id=device_id, state='queued', data={'engine': mode, 'model': cloud_settings['model'] if mode == 'cloud' else model.filename, 'frames': 0, 'detections': 0, 'events': 0, 'error': ''})
        db.add(row)
        audit(db, user, '创建识别任务', row.id)
        stop_signal = threading.Event()
        if mode == 'cloud':
            params = (row.id, device_id, settings, cloud_settings, user.name, stop_signal)
            target = run_cloud
        else:
            params = (row.id, device_id, value, is_file, str(asset_path(model)), settings, user.name, stop_signal)
            target = run
        thread = threading.Thread(target=target, args=params, daemon=True)
        asset_ids = {device.data.get('asset_id'), model.id if model else None} - {None}
        running[row.id] = {'thread': thread, 'stop': stop_signal, 'device': device_id, 'asset_ids': asset_ids}
    thread.start()
    return {'id': row.id, 'state': 'queued'}


def run(job_id, device_id, value, is_file, model_path, settings, actor, signal):
    capture = None
    stats = {'engine': 'local', 'frames': 0, 'detections': 0, 'events': 0, 'error': ''}
    final_state = 'completed'
    try:
        import cv2
        from ultralytics import YOLO
        model = YOLO(model_path)
        known_names = set(map(str, model.names.values())) | set(map(str, model.names.keys()))
        if not known_names.intersection(settings['class_map']):
            raise RuntimeError('模型类别与事件映射不匹配')
        capture = cv2.VideoCapture()
        capture.set(cv2.CAP_PROP_OPEN_TIMEOUT_MSEC, 15000)
        capture.set(cv2.CAP_PROP_READ_TIMEOUT_MSEC, 15000)
        if not capture.open(value, cv2.CAP_FFMPEG):
            raise RuntimeError('无法打开视频源')
        fps = max(1, capture.get(cv2.CAP_PROP_FPS) or 25)
        interval = max(1, int(fps * settings['interval']))
        index = 0
        last_emit = {}
        with Session.begin() as db:
            db.get(DetectionJob, job_id).state = 'running'
        while not signal.is_set():
            ok, frame = capture.read()
            if not ok:
                if is_file:
                    break
                raise RuntimeError('视频流读取中断')
            index += 1
            if index % interval:
                continue
            stats['frames'] += 1
            result = model.predict(frame, conf=settings['confidence'], imgsz=640, verbose=False, device='cpu')[0]
            for box in result.boxes:
                class_name = str(result.names[int(box.cls.item())])
                kind = settings['class_map'].get(class_name, settings['class_map'].get(str(int(box.cls.item()))))
                if not kind or kind not in settings['categories']:
                    continue
                stats['detections'] += 1
                # A per-class/per-location track cell prevents a new frame from making a
                # separate case. Actual tracker IDs can be supplied by a future provider.
                coords = [float(x) for x in box.xyxy[0].tolist()]
                cell = f'{device_id}:{kind}:{int((coords[0]+coords[2])/2/80)}:{int((coords[1]+coords[3])/2/80)}'
                if time.time() - last_emit.get(cell, 0) < 10:
                    continue
                last_emit[cell] = time.time()
                image_id = uid('ai') + '.jpg'
                image_path = DATA / 'evidence' / image_id
                cv2.imwrite(str(image_path), frame)
                crop = frame[max(0, int(coords[1])):max(1, int(coords[3])), max(0, int(coords[0])):max(1, int(coords[2]))]
                visual_hash = ''
                if crop.size:
                    pixels = cv2.resize(cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY), (8, 8)).flatten()
                    visual_hash = format(sum((int(v >= pixels.mean()) << i) for i, v in enumerate(pixels)), '016x')
                with Session.begin() as db:
                    device = db.get(Device, device_id)
                    if not device:
                        continue
                    asset = Asset(id=uid('FILE'), kind='image', path='evidence/' + image_id, filename=image_id, sha256=hashlib.sha256(image_path.read_bytes()).hexdigest(), size=image_path.stat().st_size)
                    db.add(asset)
                    db.flush()
                    payload = {'type': kind, 'location': device.data['location'], 'district': device.data['district'], 'device': device_id, 'confidence': round(float(box.conf.item()) * 100, 1), 'source': 'AI 智能识别', 'evidence': '/api/assets/' + asset.id, 'boxes': [coords], 'imageWidth': frame.shape[1], 'imageHeight': frame.shape[0], 'track_id': cell, 'note': '', 'priority': '普通', 'latitude': device.data.get('latitude'), 'longitude': device.data.get('longitude')}
                    payload['visualHash'] = visual_hash
                    row, merged = services.create_case(db, payload, actor, deduplicate=True)
                    if not merged:
                        stats['events'] += 1
            with Session.begin() as db:
                db.get(DetectionJob, job_id).data = dict(stats)
        if signal.is_set():
            final_state = 'stopped'
    except Exception as exc:
        final_state = 'failed'
        # Do not expose RTSP credentials or model-internal tracebacks in the UI.
        stats['error'] = f'识别任务失败（{type(exc).__name__}），请检查视频和模型配置'
    finally:
        if capture is not None:
            capture.release()
        with Session.begin() as db:
            row = db.get(DetectionJob, job_id)
            if row:
                row.state, row.data = final_state, dict(stats)
                audit(db, actor, '识别任务结束：' + final_state, job_id)
        with guard:
            running.pop(job_id, None)


def run_cloud(job_id, device_id, settings, provider, actor, signal):
    from PIL import Image
    stats = {'engine': 'cloud', 'model': provider['model'], 'frames': 0, 'requests': 0, 'detections': 0, 'events': 0, 'input_tokens': 0, 'output_tokens': 0, 'error': ''}
    final_state = 'stopped'
    snapshot_path = None
    try:
        with Session.begin() as db:
            db.get(DetectionJob, job_id).state = 'running'
        while not signal.is_set():
            with Session() as db:
                live = config(db, 'cloud_ai')
                active_ai = config(db, 'ai')
                # Revoking image permission or changing provider stops an existing job.
                if not live.get('enabled') or not live.get('allow_images') or active_ai.get('engine') != 'cloud':
                    break
                if any(live.get(key) != provider.get(key) for key in ('base_url', 'model', 'api_key')):
                    break
            snapshot_path = video.snapshot(device_id)
            image_bytes = snapshot_path.read_bytes()
            with Session() as db:
                live = config(db, 'cloud_ai')
                if signal.is_set() or not live.get('enabled') or not live.get('allow_images') or config(db, 'ai').get('engine') != 'cloud' or any(live.get(key) != provider.get(key) for key in ('base_url', 'model', 'api_key')):
                    break
            response = cloud.analyze(image_bytes, provider, settings['categories'])
            stats['frames'] += 1
            stats['requests'] += 1
            usage = response.get('usage') if isinstance(response.get('usage'), dict) else {}
            for key, remote in [('input_tokens', 'prompt_tokens'), ('output_tokens', 'completion_tokens')]:
                number = usage.get(remote, 0)
                if isinstance(number, int) and number >= 0:
                    stats[key] += number
            if signal.is_set():
                break
            incidents = [item for item in response['events'] if item['confidence'] >= settings['confidence']]
            stats['detections'] += len(incidents)
            if incidents:
                with Image.open(snapshot_path) as image:
                    width, height = image.size
                    grayscale = image.convert('L').resize((8, 8))
                    pixels = list(grayscale.getdata())
                    average = sum(pixels) / len(pixels)
                    visual_hash = format(sum(int(v >= average) << i for i, v in enumerate(pixels)), '016x')
                with Session.begin() as db:
                    device = db.get(Device, device_id)
                    if not device:
                        break
                    asset = Asset(id=uid('FILE'), kind='image', path=snapshot_path.relative_to(DATA).as_posix(), filename=snapshot_path.name, sha256=hashlib.sha256(image_bytes).hexdigest(), size=len(image_bytes))
                    db.add(asset)
                    db.flush()
                    for item in incidents:
                        normalized = item.get('bbox')
                        boxes = [[normalized[0] * width, normalized[1] * height, normalized[2] * width, normalized[3] * height]] if normalized else []
                        cell = f'{int((normalized[0] + normalized[2]) * 5)}:{int((normalized[1] + normalized[3]) * 5)}' if normalized else 'scene'
                        payload = {'type': item['type'], 'location': device.data['location'], 'district': device.data['district'], 'device': device_id, 'confidence': round(item['confidence'] * 100, 1), 'source': '云端视觉识别', 'evidence': '/api/assets/' + asset.id, 'boxes': boxes, 'imageWidth': width, 'imageHeight': height, 'track_id': f'cloud:{device_id}:{item["type"]}:{cell}', 'visualHash': visual_hash, 'note': item['description'], 'priority': '普通', 'latitude': device.data.get('latitude'), 'longitude': device.data.get('longitude'), 'model': provider['model']}
                        _, merged = services.create_case(db, payload, actor, deduplicate=True)
                        if not merged:
                            stats['events'] += 1
                snapshot_path = None  # retained as an immutable evidence asset
            if snapshot_path:
                snapshot_path.unlink(missing_ok=True)
                snapshot_path = None
            with Session.begin() as db:
                db.get(DetectionJob, job_id).data = dict(stats)
            if signal.wait(max(provider['sample_interval'], settings['interval'])):
                break
    except cloud.CloudError as exc:
        final_state, stats['error'] = 'failed', str(exc)
    except Exception as exc:
        final_state = 'failed'
        stats['error'] = f'云端识别任务失败（{type(exc).__name__}），请检查视频源与接口配置'
    finally:
        if snapshot_path:
            snapshot_path.unlink(missing_ok=True)
        with Session.begin() as db:
            row = db.get(DetectionJob, job_id)
            if row:
                row.state, row.data = final_state, dict(stats)
                audit(db, actor, '云端识别任务结束：' + final_state, job_id)
        with guard:
            running.pop(job_id, None)


def stop(job_id):
    if job_id in running:
        running[job_id]['stop'].set()


def shutdown():
    with guard:
        items = list(running.values())
    for item in items:
        item['stop'].set()
    for item in items:
        item['thread'].join(timeout=3)
