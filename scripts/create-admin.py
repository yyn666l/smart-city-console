"""Create the first administrator locally, including on a headless server."""
import argparse
import getpass
import os
import sys
from pathlib import Path


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--data-dir', type=Path)
    parser.add_argument('--username', default='admin')
    parser.add_argument('--name', default='系统管理员')
    parser.add_argument('--password-stdin', action='store_true', help='Read a password from stdin for automated provisioning')
    args = parser.parse_args()
    if args.data_dir:
        os.environ['URBAN_DATA_DIR'] = str(args.data_dir.resolve())
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from sqlalchemy import func, select
    from backend.store import Base, Session, User, audit, engine, init_db, uid
    from backend.security import password_hash
    Base.metadata.create_all(engine)
    with Session() as db:
        if db.scalar(select(func.count()).select_from(User)):
            raise SystemExit('系统已初始化，未修改现有账号。')
    password = sys.stdin.readline().rstrip('\r\n') if args.password_stdin else getpass.getpass('管理员密码（至少 10 位）：')
    if not args.password_stdin and password != getpass.getpass('再次输入密码：'):
        raise SystemExit('两次密码不一致，未创建账号。')
    password = password.strip()
    if not 10 <= len(password) <= 128 or not 3 <= len(args.username.strip()) <= 60 or not 1 <= len(args.name.strip()) <= 80:
        raise SystemExit('账号、名称或密码长度无效。')
    init_db()
    with Session.begin() as db:
        if db.scalar(select(func.count()).select_from(User)):
            raise SystemExit('系统已初始化，未修改现有账号。')
        user = User(id=uid('USR'), username=args.username.strip(), name=args.name.strip(), role='admin', password=password_hash(password))
        db.add(user)
        audit(db, user, '通过本机终端初始化管理员')
    print('管理员已创建，请在网页使用该账号和密码登录。')


if __name__ == '__main__':
    main()
