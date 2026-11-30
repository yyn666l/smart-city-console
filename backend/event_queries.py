from collections import Counter
from datetime import timedelta, timezone

from sqlalchemy import and_, case, func, or_, select

from .store import Case, Delivery, beijing, case_dict, visible


ORDER = (Case.created_at.desc(), Case.id.desc())
NOT_APPROVED = ('待审核', '已驳回')


def filters(view='table', q='', status='', kind='', district=''):
    clauses = [visible(Case)]
    if status:
        clauses.append(Case.status == status)
    if kind:
        clauses.append(Case.kind == kind)
    if district:
        clauses.append(Case.district == district)
    if view == 'dedup':
        clauses.append(Case.data['duplicateCount'].as_integer() > 0)
    elif view == 'upload':
        clauses.append(Case.status.not_in(NOT_APPROVED))
    elif view == 'map':
        clauses.extend((
            Case.data['latitude'].as_float().between(-90, 90),
            Case.data['longitude'].as_float().between(-180, 180),
        ))
    if q:
        fields = [Case.id, Case.kind, Case.data['location'].as_string()]
        if view != 'review':
            fields.extend((Case.device, Case.data['department'].as_string()))
        if view == 'all':
            fields.extend((Case.district, Case.status, Case.data['note'].as_string(), Case.data['source'].as_string()))
        clauses.append(or_(*(column.contains(q, autoescape=True) for column in fields)))
    return clauses


def page_of_events(db, *, view, q, status, kind, district, page, size, focus):
    if view in ('dashboard', 'map'):
        recent = db.scalars(select(Case).where(*filters(view)).order_by(*ORDER).limit(size))
        items = [case_dict(row) for row in recent]
        result = {'items': items, 'total': len(items), 'page': 1}
        if view == 'dashboard':
            queue = db.scalars(select(Case).where(*filters(status=status)).order_by(*ORDER).limit(5))
            result['queue'] = [case_dict(row) for row in queue]
        return result

    clauses = filters(view, q, status, kind, district)
    count = select(func.count()).select_from(Case).where(*clauses)
    total = db.scalar(count)
    if focus:
        target = db.execute(select(Case.created_at, Case.id).where(Case.id == focus, *clauses)).one_or_none()
        if target:
            ahead = or_(Case.created_at > target.created_at,
                        and_(Case.created_at == target.created_at, Case.id > target.id))
            page = db.scalar(count.where(ahead)) // size + 1
    if view != 'all':
        page = min(page, max(1, (total + size - 1) // size))
    rows = db.scalars(select(Case).where(*clauses).order_by(*ORDER).offset((page - 1) * size).limit(size))
    items = [case_dict(row) for row in rows]
    result = {'items': items, 'total': total, 'page': page}
    if view == 'upload':
        result['deliveries'] = deliveries_for(db, [item['id'] for item in items])
    return result


def deliveries_for(db, identifiers):
    if not identifiers:
        return []
    priorities = {'succeeded': 0, 'sending': 1, 'queued': 2, 'retrying': 3, 'failed': 4}
    rank = func.row_number().over(
        partition_by=Delivery.event_id,
        order_by=(case(priorities, value=Delivery.state, else_=5), Delivery.created_at.desc(), Delivery.id.desc()),
    )
    ranked = select(Delivery.id, rank.label('rank')).where(
        visible(Delivery), Delivery.event_id.in_(identifiers), Delivery.state.in_(tuple(priorities)),
    ).subquery()
    tasks = db.scalars(select(Delivery).join(ranked, ranked.c.id == Delivery.id).where(ranked.c.rank == 1))
    return [{'id': task.id, 'event_id': task.event_id, 'state': task.state,
             'attempts': task.attempts, 'error': task.last_error} for task in tasks]


def daily_counts(db, column, ranges, *clauses):
    counts = [
        func.count(case((and_(column >= start, column < end), 1)))
        for start, end in ranges
    ]
    return db.execute(
        select(*counts).select_from(Case).where(*clauses, column >= ranges[0][0], column < ranges[-1][1])
    ).one()


def beijing_midnight():
    return beijing().replace(hour=0, minute=0, second=0, microsecond=0)


def utc_day_range():
    today = beijing_midnight()
    return tuple(day.astimezone(timezone.utc).isoformat() for day in (today, today + timedelta(days=1)))


def summary(db):
    today = beijing_midnight()
    starts = [today + timedelta(days=offset) for offset in range(-6, 2)]
    days = [day.date().isoformat() for day in starts]
    utc = [day.astimezone(timezone.utc).isoformat() for day in starts]
    found = daily_counts(db, Case.created_at, list(zip(utc, utc[1:])), visible(Case))
    if db.bind.dialect.name == 'sqlite':
        last_action = func.json_extract(Case.data, '$.history[#-1].time')
    else:
        last_action = Case.data['history'][-1]['time'].as_string()
    closed = daily_counts(db, last_action, list(zip(days, days[1:])), visible(Case), Case.status == '已结案')

    statuses, kinds = Counter(), Counter()
    districts = {}
    groups = db.execute(
        select(Case.status, Case.kind, Case.district, func.count())
        .where(visible(Case)).group_by(Case.status, Case.kind, Case.district)
    )
    for status, kind, district, total in groups:
        statuses[status] += total
        kinds[kind] += total
        district_totals = districts.setdefault(district or '', {'total': 0, 'closed': 0})
        district_totals['total'] += total
        if status == '已结案':
            district_totals['closed'] += total

    return {'total': sum(statuses.values()), 'today': days[-2], 'by_status': dict(statuses),
            'by_kind': dict(kinds), 'by_district': districts,
            'trend': [{'date': day, 'found': new, 'closed': done} for day, new, done in zip(days, found, closed)]}
