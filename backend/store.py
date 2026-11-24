import hashlib
import json
import os
import secrets
from datetime import datetime, timezone, timedelta
from pathlib import Path

from sqlalchemy import JSON, Boolean, Column, Float, Integer, String, Text, cast, create_engine, event, select
from sqlalchemy.orm import declarative_base, sessionmaker

ROOT = Path(__file__).resolve().parents[1]
DATA = Path(os.environ.get('URBAN_DATA_DIR', ROOT / 'data')).resolve()
DATA.mkdir(parents=True, exist_ok=True)
for folder in ('uploads', 'streams', 'evidence', 'models', 'backups'):
    (DATA / folder).mkdir(exist_ok=True)
DB_URL = os.environ.get('URBAN_DATABASE_URL', 'sqlite:///' + (DATA / 'urban.db').as_posix())
engine = create_engine(DB_URL, connect_args={'check_same_thread': False, 'timeout': 30} if DB_URL.startswith('sqlite:') else {}, pool_pre_ping=True)
if DB_URL.startswith('sqlite:'):
    @event.listens_for(engine, 'connect')
    def sqlite_pragmas(connection, _):
        connection.execute('PRAGMA journal_mode=WAL')
        connection.execute('PRAGMA foreign_keys=ON')
Session = sessionmaker(engine, expire_on_commit=False)
Base = declarative_base()


def begin_sqlite_write(db):
    if db.get_bind().dialect.name == 'sqlite':
        db.connection().exec_driver_sql('BEGIN IMMEDIATE')


def now():
    return datetime.now(timezone.utc).isoformat()


def beijing(value=None):
    return (datetime.fromisoformat(value) if value else datetime.now(timezone.utc)).astimezone(timezone(timedelta(hours=8)))


def uid(prefix):
    return prefix + '-' + secrets.token_hex(8)


class User(Base):
    __tablename__ = 'users'
    id = Column(String, primary_key=True)
    username = Column(String(60), unique=True, nullable=False)
    password = Column(Text, nullable=False)
    name = Column(String(80), nullable=False)
    role = Column(String(20), nullable=False)
    active = Column(Boolean, default=True)
    created_at = Column(String, default=now)


class LoginSession(Base):
    __tablename__ = 'sessions'
    token_hash = Column(String, primary_key=True)
    user_id = Column(String, nullable=False, index=True)
    expires = Column(Float, nullable=False)


class Device(Base):
    __tablename__ = 'devices'
    id = Column(String, primary_key=True)
    data = Column(JSON, nullable=False)
    source_cipher = Column(Text, default='')
    created_at = Column(String, default=now)


class RemovedItem(Base):
    __tablename__ = 'removed_items'
    scope = Column(String, primary_key=True)
    identifier = Column(String, primary_key=True)


def visible(model):
    return ~select(RemovedItem.identifier).where(
        RemovedItem.scope == model.__tablename__,
        RemovedItem.identifier == cast(model.id, String),
    ).exists()


def hide(db, model, identifier):
    key = (model.__tablename__, str(identifier))
    if not db.get(RemovedItem, key):
        db.add(RemovedItem(scope=key[0], identifier=key[1]))


class EventKind(Base):
    __tablename__ = 'event_kinds'
    name = Column(String(32), primary_key=True)
    created_at = Column(String, default=now)


class Recording(Base):
    __tablename__ = 'recordings'
    id = Column(String, primary_key=True)
    device_id = Column(String, nullable=False, index=True)
    device_name = Column(String(120), nullable=False)
    vehicle_no = Column(String(40), nullable=False, default='')
    camera_view = Column(String(16), nullable=False, default='')
    path = Column(Text, nullable=False, unique=True)
    started_at = Column(Float, nullable=False, index=True)
    ended_at = Column(Float, nullable=False)
    size = Column(Integer, nullable=False)


class Case(Base):
    __tablename__ = 'events'
    id = Column(String, primary_key=True)
    status = Column(String(20), nullable=False, index=True)
    kind = Column(String(80), nullable=False, index=True)
    district = Column(String(80), default='', index=True)
    device = Column(String, default='', index=True)
    created_at = Column(String, default=now, index=True)
    version = Column(Integer, default=1, nullable=False)
    data = Column(JSON, nullable=False)


class Asset(Base):
    __tablename__ = 'assets'
    id = Column(String, primary_key=True)
    filename = Column(String(200), nullable=False)
    path = Column(Text, nullable=False)
    kind = Column(String(20), nullable=False)
    sha256 = Column(String, nullable=False)
    size = Column(Integer, nullable=False)
    created_at = Column(String, default=now)


class Setting(Base):
    __tablename__ = 'settings'
    key = Column(String, primary_key=True)
    value = Column(JSON, nullable=False)


class Audit(Base):
    __tablename__ = 'audit'
    id = Column(Integer, primary_key=True, autoincrement=True)
    created_at = Column(String, default=now)
    actor = Column(String, nullable=False)
    action = Column(String, nullable=False)
    target = Column(String, default='')
    data = Column(JSON, default=dict)


class Delivery(Base):
    __tablename__ = 'deliveries'
    id = Column(String, primary_key=True)
    event_id = Column(String, nullable=False, index=True)
    state = Column(String, default='queued', index=True)
    attempts = Column(Integer, default=0)
    next_attempt = Column(Float, default=0)
    last_error = Column(Text, default='')
    receipt = Column(Text, default='')
    created_at = Column(String, default=now)


class DetectionJob(Base):
    __tablename__ = 'detection_jobs'
    id = Column(String, primary_key=True)
    device_id = Column(String, nullable=False)
    state = Column(String, default='queued')
    data = Column(JSON, default=dict)
    created_at = Column(String, default=now)


KINDS = [
    '店外经营', '占道经营', '游商小贩', '乱堆物料', '违规户外广告', '沿街晾挂',
    '暴露垃圾', '垃圾箱满溢', '非机动车违停', '垃圾堆放', '道路遗撒',
]


CITY_NAME = '黄山市'
DISTRICTS_BY_CITY = {
    CITY_NAME: ['屯溪区', '黄山区', '徽州区', '歙县', '休宁县', '黟县', '祁门县'],
    '芜湖市': ['镜湖区', '弋江区', '鸠江区', '湾沚区', '繁昌区', '南陵县', '无为市'],
}
DISTRICTS = [district for districts in DISTRICTS_BY_CITY.values() for district in districts]


DEFAULTS = {
    'rules': {'seconds': 300, 'meters': 50, 'similarity': 0.85, 'enabled': True},
    'ai': {'engine': 'local', 'confidence': 0.8, 'interval': 2, 'enabled': False, 'categories': KINDS.copy(), 'model_id': '', 'class_map': {}},
    'cloud_ai': {'provider': 'openai', 'base_url': 'https://api.openai.com/v1', 'model': '', 'api_key': '', 'timeout': 45, 'sample_interval': 15, 'max_tokens': 1200, 'enabled': False, 'allow_images': False},
    'settings': {'name': '智慧城管平台', 'department': '城市管理局', 'autoReport': False, 'city': CITY_NAME, 'districts': DISTRICTS, 'districts_by_city': DISTRICTS_BY_CITY},
    'reporting': {'enabled': False, 'url': '', 'token': '', 'timeout': 15},
    'map': {'tileUrl': '', 'attribution': '', 'latitude': 29.715, 'longitude': 118.338, 'zoom': 13},
}


def init_db():
    Base.metadata.create_all(engine)
    with Session.begin() as db:
        for key, value in DEFAULTS.items():
            row = db.get(Setting, key)
            if row is None:
                db.add(Setting(key=key, value=value))
            elif key == 'settings' and (row.value.get('city') != CITY_NAME or row.value.get('districts') != DISTRICTS
                                        or row.value.get('districts_by_city') != DISTRICTS_BY_CITY):
                row.value = {**row.value, 'city': CITY_NAME, 'districts': DISTRICTS, 'districts_by_city': DISTRICTS_BY_CITY}
            elif (key == 'map' and 'provider' not in row.value
                  and (row.value.get('latitude'), row.value.get('longitude')) == (31.86, 117.28)):
                row.value = {**row.value, 'latitude': value['latitude'], 'longitude': value['longitude']}
        db.query(DetectionJob).filter(DetectionJob.state.in_(['queued', 'running'])).update({'state': 'interrupted'})


def config(db, key):
    row = db.get(Setting, key)
    return {**DEFAULTS.get(key, {}), **(row.value if row else {})}


def audit(db, user, action, target='', data=None):
    db.add(Audit(actor=user.name if hasattr(user, 'name') else str(user), action=action, target=target, data=data or {}))


def case_dict(row):
    return {**row.data, 'id': row.id, 'type': row.kind, 'district': row.district, 'device': row.device,
            'status': row.status, 'createdAt': row.created_at, 'date': beijing(row.created_at).strftime('%Y-%m-%d'),
            'time': beijing(row.created_at).strftime('%H:%M:%S'), 'version': row.version}


def asset_path(asset):
    path = (DATA / asset.path).resolve()
    if DATA not in path.parents or not path.is_file():
        raise FileNotFoundError('文件不存在')
    return path
