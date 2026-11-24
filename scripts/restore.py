"""Restore a backup into a NEW data directory; never overwrite a running database."""
import argparse
import shutil
import sqlite3
import zipfile
from pathlib import Path

parser = argparse.ArgumentParser()
parser.add_argument('archive', type=Path)
parser.add_argument('destination', type=Path)
args = parser.parse_args()
target = args.destination.resolve()
if target.exists() and any(target.iterdir()):
    raise SystemExit('目标目录必须为空；请恢复到新目录，避免覆盖现有数据。')
with zipfile.ZipFile(args.archive) as archive:
    names = set(archive.namelist())
    if not {'urban.db', 'secret.key'} <= names:
        raise SystemExit('备份不完整')
    for item in archive.infolist():
        path = (target / item.filename).resolve()
        if target not in path.parents or item.file_size > 2 * 1024**3:
            raise SystemExit('备份包含不安全的路径或过大文件')
    target.mkdir(parents=True, exist_ok=True)
    for item in archive.infolist():
        path = target / item.filename
        if item.is_dir():
            path.mkdir(parents=True, exist_ok=True)
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            with archive.open(item) as source, path.open('xb') as output:
                shutil.copyfileobj(source, output)
connection = sqlite3.connect(target / 'urban.db')
try:
    if connection.execute('PRAGMA integrity_check').fetchone()[0] != 'ok':
        raise SystemExit('数据库完整性检查失败')
    connection.execute('DELETE FROM sessions')
    connection.commit()
finally:
    connection.close()
print('备份已恢复到：' + str(target))
print('启动服务前设置 URBAN_DATA_DIR 为该目录。')
