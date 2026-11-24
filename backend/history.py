import hashlib
import json
from datetime import date, datetime, time, timezone
from typing import Literal

from cryptography.fernet import InvalidToken
from fastapi import HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import String, cast, select

from .security import cipher
from .store import Audit, Case, Delivery, DetectionJob, Session, audit, beijing, begin_sqlite_write, hide, visible

PREVIEW_TTL = 900
SCOPES = {'events': Case, 'deliveries': Delivery, 'detection_jobs': DetectionJob, 'audit': Audit}


class PreviewRequest(BaseModel):
    before: date | None = None
    scopes: set[Literal['events', 'deliveries', 'detection_jobs', 'audit']] = Field(min_length=1, max_length=4)
    record_id: str | None = Field(default=None, max_length=128)


class CleanupRequest(BaseModel):
    preview_token: str = Field(min_length=1, max_length=2048)


def _selection(model, cutoff, record_id):
    statement = select(model.id).where(visible(model)).order_by(model.id)
    if cutoff:
        statement = statement.where(model.created_at < cutoff)
    if record_id:
        statement = statement.where(cast(model.id, String) == record_id)
    return statement


def _snapshot(db, cutoff, scopes, record_id):
    selection = {key: [] for key in SCOPES}
    for scope in scopes:
        selection[scope] = list(db.scalars(_selection(SCOPES[scope], cutoff, record_id)))
    return selection


def _remove(db, model, identifier):
    row = db.get(model, identifier)
    if model is Case:
        keep = db.scalar(select(Delivery.id).where(Delivery.event_id == identifier).limit(1)) is not None
    elif model is Delivery:
        keep = db.get(Case, row.event_id) is not None or row.state in ('queued', 'retrying', 'sending')
    elif model is DetectionJob:
        keep = row.state in ('queued', 'running')
    else:
        keep = False
    if keep:
        hide(db, model, identifier)
    else:
        db.delete(row)
    return keep


def _digest(snapshot):
    return hashlib.sha256(json.dumps(snapshot, separators=(',', ':')).encode()).hexdigest()


def _counts(snapshot):
    return {key: len(rows) for key, rows in snapshot.items()}


def _cutoff(before):
    return datetime.combine(before, time.min, beijing().tzinfo).astimezone(timezone.utc).isoformat()


def preview(body, user):
    if body.before == date.min:
        raise HTTPException(422, '请输入有效的截止日期')
    record_id = body.record_id.strip() if body.record_id is not None else None
    if record_id == '':
        raise HTTPException(422, '请输入有效的记录编号')
    if record_id and len(body.scopes) != 1:
        raise HTTPException(422, '按记录编号清理时请选择单个范围')
    scopes = sorted(body.scopes)
    cutoff = _cutoff(body.before) if body.before else None
    with Session() as db:
        selection = _snapshot(db, cutoff, scopes, record_id)
    details = {'purpose': 'history_cleanup', 'user': user.id, 'cutoff': cutoff, 'record_id': record_id,
               'scopes': scopes, 'digest': _digest(selection)}
    return {
        'before': body.before.isoformat() if body.before else None, 'scopes': scopes, 'record_id': record_id,
        'counts': _counts(selection), 'preview_token': cipher.encrypt(json.dumps(details).encode()).decode(),
        'expires_in': PREVIEW_TTL,
    }

def apply(body, user):
    try:
        details = json.loads(cipher.decrypt(body.preview_token.encode('ascii'), ttl=PREVIEW_TTL))
    except (InvalidToken, ValueError):
        raise HTTPException(409, '清理预览已失效，请重新预览') from None
    if not isinstance(details, dict) or details.get('purpose') != 'history_cleanup':
        raise HTTPException(409, '清理预览已失效，请重新预览')
    if details['user'] != user.id:
        raise HTTPException(403, '请使用当前账号重新预览')
    cutoff, scopes, record_id = details['cutoff'], details['scopes'], details.get('record_id')
    with Session.begin() as db:
        begin_sqlite_write(db)
        if db.get_bind().dialect.name != 'sqlite':
            for scope in ('events', 'deliveries', 'detection_jobs', 'audit'):
                if scope in scopes:
                    db.execute(_selection(SCOPES[scope], cutoff, record_id).with_for_update()).all()
        selection = _snapshot(db, cutoff, scopes, record_id)
        if details['digest'] != _digest(selection):
            raise HTTPException(409, '清理范围已变化，请重新预览')
        retained = 0
        for scope, identifiers in selection.items():
            for identifier in identifiers:
                retained += _remove(db, SCOPES[scope], identifier)
        counts = _counts(selection)
        audit(db, user, '手动清理历史数据', '', {'before': cutoff, 'scopes': scopes, 'counts': counts, 'retained': retained})
    return {'counts': counts, 'retained': retained}
