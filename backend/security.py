import hashlib
import hmac
import secrets
import time
from urllib.parse import urlsplit

from cryptography.fernet import Fernet
from fastapi import Depends, HTTPException, Request

from .store import DATA, LoginSession, Session, User

key_file = DATA / 'secret.key'
if not key_file.exists():
    try:
        with key_file.open('xb') as handle:
            handle.write(Fernet.generate_key())
    except FileExistsError:
        pass
cipher = Fernet(key_file.read_bytes())


def password_hash(password):
    salt = secrets.token_hex(16)
    digest = hashlib.scrypt(password.encode(), salt=salt.encode(), n=16384, r=8, p=1).hex()
    return 'scrypt$' + salt + '$' + digest


def verify_password(password, encoded):
    try:
        _, salt, expected = encoded.split('$')
        actual = hashlib.scrypt(password.encode(), salt=salt.encode(), n=16384, r=8, p=1).hex()
        return hmac.compare_digest(actual, expected)
    except (ValueError, TypeError):
        return False


def encrypt(value):
    return cipher.encrypt(value.encode()).decode() if value else ''


def decrypt(value):
    return cipher.decrypt(value.encode()).decode() if value else ''


def token_hash(token):
    return hashlib.sha256(token.encode()).hexdigest()


def current_user(request: Request):
    token = request.cookies.get('urban_session', '')
    with Session() as db:
        session = db.get(LoginSession, token_hash(token)) if token else None
        if not session or session.expires < time.time():
            raise HTTPException(401, '请先登录')
        user = db.get(User, session.user_id)
        if not user or not user.active:
            raise HTTPException(401, '账号已停用')
        return user


def roles(*allowed):
    def require(user=Depends(current_user)):
        if user.role not in allowed:
            raise HTTPException(403, '当前账号没有此操作权限')
        return user
    return require


def user_dict(user):
    return {'id': user.id, 'username': user.username, 'name': user.name, 'role': user.role, 'active': user.active}


def same_origin(request):
    origin = request.headers.get('origin')
    if origin:
        try:
            valid = urlsplit(origin).netloc == request.headers.get('host')
        except ValueError:
            valid = False
        if not valid:
            raise HTTPException(403, '请求来源无效')


def checked_url(value, schemes=('http', 'https'), credentials=False):
    try:
        parts = urlsplit(value)
        port = parts.port
        valid = parts.scheme in schemes and bool(parts.hostname) and (port is None or port > 0)
        if not credentials and (parts.username is not None or parts.password is not None):
            valid = False
    except (ValueError, TypeError):
        valid = False
    if not valid:
        raise HTTPException(422, '接口地址或端口无效')
    return parts
