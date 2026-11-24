"""Build a data-free platform release with file hashes and optional MediaMTX binaries."""
import argparse
import hashlib
import io
import json
import tarfile
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path


def source_files(root):
    root_names = (
        'README.md', 'MAINTENANCE.md', 'DEPLOY-LINUX.md', 'DEPLOY-DEBIAN13.md', 'ACCEPTANCE.md', 'requirements.txt',
        'requirements-ai.txt', 'requirements-lock.txt', 'package.json', 'start.mjs',
        'server.mjs', 'Start-CityConsole.cmd', '.gitignore', '.gitattributes',
    )
    yield from (root / name for name in root_names)
    for directory in ('backend', 'dist', 'scripts', 'tests', 'deploy'):
        for path in (root / directory).rglob('*'):
            if not path.is_file() or '__pycache__' in path.parts or path.suffix == '.pyc':
                continue
            if directory == 'scripts' and path.suffix not in ('.py', '.ps1', '.sh'):
                continue
            yield path


def runtime_files(directory, target):
    platforms = ('windows_amd64',) if target == 'windows' else ('linux_amd64', 'linux_arm64')
    for platform in platforms:
        for name in ('LICENSE', 'mediamtx.exe' if platform.startswith('windows') else 'mediamtx'):
            path = directory / platform / name
            if not path.is_file() or path.is_symlink():
                raise SystemExit(f'缺少 MediaMTX 发布文件：{platform}/{name}')
            yield f'runtime/mediamtx/{platform}/{name}', path.read_bytes()


def write_archive(destination, payload, timestamp):
    prefix = 'smart-city-console/'
    if destination.suffix == '.zip':
        with zipfile.ZipFile(destination, 'x', zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
            for name, raw in payload.items():
                archive.writestr(prefix + name, raw)
        with zipfile.ZipFile(destination) as archive:
            assert set(archive.namelist()) == {prefix + name for name in payload}
            assert all(archive.read(prefix + name) == raw for name, raw in payload.items())
        return
    with tarfile.open(destination, 'x:gz', compresslevel=6) as archive:
        for name, raw in payload.items():
            info = tarfile.TarInfo(prefix + name)
            info.size, info.mtime = len(raw), int(timestamp.timestamp())
            info.mode = 0o755 if name.endswith(('.sh', '/mediamtx')) else 0o644
            archive.addfile(info, io.BytesIO(raw))
    with tarfile.open(destination, 'r:gz') as archive:
        assert all(member.isfile() and member.name.startswith(prefix) and '..' not in member.name.split('/') for member in archive.getmembers())
        assert all(archive.extractfile(prefix + name).read() == raw for name, raw in payload.items())


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--output-dir', type=Path, required=True)
    parser.add_argument('--target', choices=('linux', 'windows', 'debian13'), default='linux', help='debian13 is a compatibility alias for linux')
    parser.add_argument('--mediamtx-dir', type=Path)
    args = parser.parse_args()
    if args.target == 'debian13':
        args.target = 'linux'
    if args.target == 'windows' and not args.mediamtx_dir:
        parser.error('Windows 一体包需要 --mediamtx-dir')
    root = Path(__file__).resolve().parents[1]
    output = args.output_dir.resolve()
    output.mkdir(parents=True, exist_ok=True)
    version = json.loads((root / 'package.json').read_text(encoding='utf-8'))['version']
    suffix = '-mediamtx' if args.mediamtx_dir else ''
    extension = 'zip' if args.target == 'windows' else 'tar.gz'
    destination = output / f'smart-city-console-{version}-{args.target}{suffix}.{extension}'
    if destination.exists():
        raise SystemExit('交付包已存在，请使用新的输出目录。')

    payload = {}
    for path in sorted(source_files(root)):
        if path.is_symlink():
            raise SystemExit('源码包含符号链接，未打包。')
        if path.name in ('secret.key', 'urban.db', '.env'):
            raise SystemExit('拒绝将运行数据或密钥加入源码包。')
        relative = path.relative_to(root).as_posix()
        raw = path.read_bytes()
        if path.suffix in ('.sh', '.service') or relative == 'deploy/nginx.conf':
            raw = raw.removeprefix(b'\xef\xbb\xbf').replace(b'\r\n', b'\n')
        payload[relative] = raw
    if args.mediamtx_dir:
        payload.update(runtime_files(args.mediamtx_dir, args.target))
    hashes = {name: hashlib.sha256(raw).hexdigest() for name, raw in payload.items()}
    payload['MANIFEST.sha256'] = ''.join(f'{digest}  {name}\n' for name, digest in hashes.items()).encode('utf-8')
    timestamp = datetime.now(timezone(timedelta(hours=8)))
    payload['release-info.json'] = json.dumps({
        'version': version,
        'target': 'Windows x64' if args.target == 'windows' else 'Linux',
        'createdAt': timestamp.isoformat(),
        'files': len(hashes),
        'mediaMtxIncluded': bool(args.mediamtx_dir),
        'runtimeDataIncluded': False,
    }, ensure_ascii=False, indent=2).encode('utf-8')
    write_archive(destination, payload, timestamp)
    digest = hashlib.sha256(destination.read_bytes()).hexdigest()
    print(json.dumps({'archive': str(destination), 'bytes': destination.stat().st_size, 'sha256': digest, 'files': len(payload)}, ensure_ascii=False))


if __name__ == '__main__':
    main()
