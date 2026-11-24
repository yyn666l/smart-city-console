import hashlib
import math
import time
from datetime import datetime, timedelta, timezone

import httpx
from fastapi import HTTPException
from sqlalchemy import select, update

from .security import decrypt
from .store import KINDS, Audit, Case, Delivery, Device, EventKind, Session, audit, beijing, case_dict, config, now, uid, visible

TRANSITIONS = {'待审核': ['处置中', '已驳回'], '处置中': ['待核查'], '待核查': ['已结案', '处置中']}


def event_kinds(db):
    return [*KINDS, *db.scalars(select(EventKind.name).order_by(EventKind.created_at, EventKind.name))]


def distance(a, b):
    if None in (a.get('latitude'), a.get('longitude'), b.get('latitude'), b.get('longitude')):
        return None
    lat1, lat2 = math.radians(a['latitude']), math.radians(b['latitude'])
    dlat, dlon = lat2 - lat1, math.radians(b['longitude'] - a['longitude'])
    x = math.sin(dlat / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(dlon / 2) ** 2
    return 6371000 * 2 * math.asin(min(1, math.sqrt(x)))


def create_case(db, payload, user, deduplicate=False):
    if payload['type'] not in event_kinds(db):
        raise HTTPException(422, '事件类型不受支持')
    device = payload.get('device', '')
    if device and not db.get(Device, device):
        raise HTTPException(404, '采集设备不存在')
    rules = config(db, 'rules')
    if deduplicate and rules.get('enabled'):
        cutoff = (datetime.now(timezone.utc) - timedelta(seconds=rules['seconds'])).isoformat()
        candidates = db.scalars(select(Case).where(visible(Case), Case.kind == payload['type'], Case.created_at >= cutoff, Case.status.in_(['待审核', '处置中', '待核查']))).all()
        for existing in candidates:
            meters = distance(payload, existing.data)
            same_place = meters <= rules['meters'] if meters is not None else bool(device and device == existing.device and payload.get('location') == existing.data.get('location'))
            same_evidence = payload.get('fingerprint') and payload.get('fingerprint') == existing.data.get('fingerprint')
            # No visual-similarity claim without a descriptor. Exact fingerprints or overlapping
            # tracked detections are required, so unrelated problems are not silently merged.
            same_track = payload.get('track_id') and payload.get('track_id') == existing.data.get('track_id')
            visual_ok = True
            if payload.get('visualHash') and existing.data.get('visualHash'):
                differing = (int(payload['visualHash'], 16) ^ int(existing.data['visualHash'], 16)).bit_count()
                visual_ok = 1 - differing / 64 >= rules['similarity']
            same_target = same_evidence or (same_track and visual_ok)
            if same_place and same_target:
                data = dict(existing.data)
                data['duplicateCount'] = data.get('duplicateCount', 0) + 1
                data['lastSeenAt'] = now()
                data['duplicates'] = (data.get('duplicates', []) + [{'time': now(), 'evidence': payload.get('evidence', '')}])[-100:]
                existing.data = data
                existing.version += 1
                audit(db, user, '合并重复发现', existing.id)
                return existing, True
    identifier = 'SJ-' + beijing().strftime('%Y%m%d') + '-' + uid('')[1:9].upper()
    data = {key: value for key, value in payload.items() if key not in ('type', 'device', 'district')}
    data.update({'history': [], 'department': '', 'reported': False, 'duplicateCount': 0, 'priority': payload.get('priority', '普通'), 'note': payload.get('note', '')})
    row = Case(id=identifier, status='待审核', kind=payload['type'], district=payload.get('district', ''), device=device, data=data)
    db.add(row)
    audit(db, user, '登记事件', identifier)
    db.flush()
    return row, False


def transition(db, identifier, payload, user):
    row = db.get(Case, identifier)
    if not row:
        raise HTTPException(404, '事件不存在')
    target, note = payload['status'], payload.get('note', '').strip()
    if payload.get('version') != row.version:
        raise HTTPException(409, '记录已被其他人员更新，请刷新后重试')
    if target not in TRANSITIONS.get(row.status, []):
        raise HTTPException(409, '当前状态不允许此操作')
    if user.role == 'operator' and (row.status != '处置中' or target != '待核查'):
        raise HTTPException(403, '处置人员只能提交处置反馈')
    if (target == '已驳回' or row.status == '处置中' or (row.status == '待核查' and target == '处置中')) and not note:
        raise HTTPException(422, '请填写审核或处置说明')
    data = dict(row.data)
    if row.status == '待审核' and target == '处置中':
        department = payload.get('department', '').strip()
        if not department:
            raise HTTPException(422, '请指定责任部门')
        data['department'] = department
    data['note'] = note
    data['priority'] = payload.get('priority', data.get('priority', '普通'))
    data['history'] = data.get('history', []) + [{'time': beijing().strftime('%Y-%m-%d %H:%M:%S'), 'action': f'{row.status} → {target}', 'note': note, 'actor': user.name}]
    if payload.get('evidence'):
        data['feedbackEvidence'] = payload['evidence']
    result = db.execute(update(Case).where(Case.id == identifier, Case.version == payload['version']).values(status=target, data=data, version=row.version + 1))
    if result.rowcount != 1:
        raise HTTPException(409, '记录已被其他人员更新，请刷新后重试')
    audit(db, user, '事件流转：' + target, identifier)
    if target == '处置中' and config(db, 'settings').get('autoReport'):
        enqueue_delivery(db, identifier, user)
    db.flush()
    db.expire_all()
    return db.get(Case, identifier)


def enqueue_delivery(db, identifier, user):
    row = db.scalar(select(Case).where(Case.id == identifier).with_for_update())
    if not row or row.status in ['待审核', '已驳回']:
        raise HTTPException(409, '只能上报审核通过的事件')
    reporting = config(db, 'reporting')
    if not reporting.get('enabled') or not reporting.get('url'):
        raise HTTPException(409, '请先配置事件上报接口')
    tasks = db.scalars(select(Delivery).where(Delivery.event_id == identifier).order_by(Delivery.created_at, Delivery.id)).all()
    # Reuse any still-active or already-successful delivery first. This keeps a
    # concurrent/in-flight attempt from being duplicated.
    for state in ('succeeded', 'sending', 'queued', 'retrying'):
        previous = next((task for task in tasks if task.state == state), None)
        if previous:
            return previous
    # A failed delivery must be requeued under its original ID. The delivery ID is
    # also the Idempotency-Key, so creating a replacement here could make the
    # receiver accept the same event twice. Older databases may contain several
    # failed attempts from this bug; deterministically reuse the oldest one.
    if tasks:
        task = tasks[0]
        task.state, task.attempts, task.next_attempt = 'queued', 0, 0
        audit(db, user, '重新加入上报队列', identifier, {'delivery': task.id})
        db.flush()
        return task
    task = Delivery(id=uid('UP'), event_id=identifier)
    db.add(task)
    audit(db, user, '加入上报队列', identifier)
    db.flush()
    return task


def delivery_tick():
    with Session() as db:
        settings = config(db, 'reporting')
        if not settings.get('enabled') or not settings.get('url'):
            return
        ids = db.scalars(select(Delivery.id).where(Delivery.state.in_(['queued', 'retrying']), Delivery.next_attempt <= time.time()).limit(5)).all()
    for task_id in ids:
        with Session.begin() as db:
            task = db.get(Delivery, task_id)
            if not task or task.state not in ('queued', 'retrying'):
                continue
            row = db.get(Case, task.event_id)
            if not row:
                task.state, task.last_error = 'failed', '关联事件不存在'
                continue
            task.state, task.attempts = 'sending', task.attempts + 1
            payload = case_dict(row)
        try:
            headers = {'Idempotency-Key': task_id}
            if settings.get('token'):
                headers['Authorization'] = 'Bearer ' + decrypt(settings['token'])
            with httpx.Client(timeout=min(60, max(2, settings.get('timeout', 15))), follow_redirects=False, trust_env=False) as client:
                response = client.post(settings['url'], json=payload, headers=headers)
                response.raise_for_status()
                receipt = response.text[:2000]
            with Session.begin() as db:
                task = db.get(Delivery, task_id)
                task.state, task.receipt, task.last_error = 'succeeded', receipt, ''
                row = db.get(Case, task.event_id)
                row.data = {**row.data, 'reported': True, 'reportedAt': now()}
                row.version += 1
                audit(db, '上报服务', '上报成功', row.id)
        except Exception as exc:
            with Session.begin() as db:
                task = db.get(Delivery, task_id)
                task.state = 'failed' if task.attempts >= 5 else 'retrying'
                task.next_attempt = time.time() + min(3600, 15 * 2 ** task.attempts)
                task.last_error = f'接口请求失败：{type(exc).__name__}'
                audit(db, '上报服务', '上报失败，等待重试' if task.state == 'retrying' else '上报失败', task.event_id)
