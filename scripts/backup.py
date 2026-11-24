"""Consistent, cross-platform data backup without browser authentication."""
import argparse
import hashlib
import json
import sqlite3
import tempfile
import zipfile
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--data-dir', required=True, type=Path)
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()
    data, output = args.data_dir.resolve(), args.output.resolve()
    if not (data / 'urban.db').is_file() or not (data / 'secret.key').is_file():
        raise SystemExit('数据目录缺少数据库或密钥，未创建备份。')
    output.parent.mkdir(parents=True, exist_ok=True)
    manifest = {'createdAt': datetime.now(timezone.utc).isoformat(), 'sha256': {}}
    with tempfile.TemporaryDirectory(prefix='urban-backup-') as temporary:
        copy = Path(temporary) / 'urban.db'
        with closing(sqlite3.connect((data / 'urban.db').as_uri() + '?mode=ro', uri=True)) as source, closing(sqlite3.connect(copy)) as target:
            source.backup(target)
            if target.execute('PRAGMA integrity_check').fetchone()[0] != 'ok':
                raise SystemExit('数据库完整性检查失败。')
        with zipfile.ZipFile(output, 'x', zipfile.ZIP_DEFLATED) as archive:
            files = [(copy, 'urban.db'), (data / 'secret.key', 'secret.key')]
            for folder in ('uploads', 'evidence', 'models'):
                files.extend((path, path.relative_to(data).as_posix()) for path in (data / folder).rglob('*') if path.is_file())
            for path, name in files:
                if path.is_symlink() or (path != copy and data not in path.resolve().parents):
                    raise SystemExit('数据包含链接到目录外部的文件，已停止备份。')
                archive.write(path, name)
                digest = hashlib.sha256()
                with path.open('rb') as handle:
                    for block in iter(lambda: handle.read(1024 * 1024), b''):
                        digest.update(block)
                manifest['sha256'][name] = digest.hexdigest()
            archive.writestr('manifest.json', json.dumps(manifest, ensure_ascii=False, indent=2))
    try:
        output.chmod(0o600)
    except OSError:
        pass
    print(json.dumps({'path': str(output), 'files': len(manifest['sha256']), 'bytes': output.stat().st_size}, ensure_ascii=False))


if __name__ == '__main__':
    main()
