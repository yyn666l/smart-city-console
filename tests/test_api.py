import io
import os
import tempfile

os.environ['URBAN_DATA_DIR'] = tempfile.mkdtemp(prefix='urban-test-')

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from backend.main import app
from backend.store import Session, Asset, Audit, Case, Delivery, Device, Setting, init_db, uid
from backend import services


@pytest.fixture(scope='module')
def client():
    with TestClient(app) as value:
        yield value


def dispatched_event(client, kind='暴露垃圾'):
    created = client.post('/api/events', json={'type': kind, 'location': '上报幂等验收点', 'district': '屯溪区'})
    assert created.status_code == 201, created.text
    event = created.json()
    response = client.post(f"/api/events/{event['id']}/transition", json={'status': '处置中', 'department': '环境卫生管理处', 'version': event['version']})
    assert response.status_code == 200, response.text
    return response.json()


def test_setup_login_and_sessions(client):
    assert client.get('/api/bootstrap').status_code == 401
    assert client.get('/api/health').json()['setupRequired']
    assert client.post('/api/setup', json={'username': 'admin', 'password': 'SecureTest!1028', 'name': '验收管理员'}).status_code == 200
    assert client.cookies.get('urban_session')
    assert client.post('/api/setup', json={'username': 'admin', 'password': 'SecureTest!1028'}).status_code == 409
    assert client.post('/api/events', headers={'Origin': 'https://evil.example'}, json={}).status_code == 403


def test_event_kinds_support_nine_history_and_admin_added_kinds(client):
    expected = [
        '店外经营', '占道经营', '游商小贩', '乱堆物料', '违规户外广告', '沿街晾挂',
        '暴露垃圾', '垃圾箱满溢', '非机动车违停', '垃圾堆放', '道路遗撒',
    ]
    assert services.KINDS == expected
    assert client.get('/api/bootstrap').json()['event_kinds'] == expected

    for kind in ('游商小贩', '垃圾堆放'):
        response = client.post('/api/events', json={'type': kind, 'location': '分类验收点', 'district': '屯溪区'})
        assert response.status_code == 201
        assert response.json()['type'] == kind
        assert response.json()['status'] == '待审核'

    name = '测试新增类别'
    added = client.post('/api/event-kinds', json={'name': name})
    assert added.status_code == 201 and added.json() == {'name': name}
    assert name in client.get('/api/bootstrap').json()['event_kinds']
    assert client.post('/api/event-kinds', json={'name': name}).status_code == 409
    assert client.post('/api/event-kinds', json={'name': '店外经营'}).status_code == 409

    created = client.post('/api/events', json={'type': name, 'location': '新增类别验收点', 'district': '屯溪区'})
    assert created.status_code == 201
    event = created.json()
    assert event['type'] == name and event['status'] == '待审核' and event['source'] == '人工登记'
    listing = client.get('/api/events', params={'status': '待审核', 'kind': name}).json()
    assert listing['total'] == 1
    assert [item['id'] for item in listing['items']] == [event['id']]

    unregistered = client.post('/api/events', json={'type': '未登记类别', 'location': '分类验收点', 'district': '屯溪区'})
    assert unregistered.status_code == 422
    assert unregistered.json()['detail'] == '事件类型不受支持'


def test_event_workflow_concurrency_evidence_and_permissions(client):
    picture = io.BytesIO()
    Image.new('RGB', (120, 80), '#3388cc').save(picture, 'PNG')
    upload = client.post('/api/uploads/image', files={'file': ('evidence.png', picture.getvalue(), 'image/png')})
    assert upload.status_code == 201
    image = upload.json()['url']
    assert client.get(image).status_code == 200
    payload = {'name': '测试点位', 'location': '测试道路东口', 'district': '屯溪区', 'protocol': 'RTSP', 'source': 'rtsp://private-user:private-pass@127.0.0.1:65530/live'}
    device = client.post('/api/devices', json=payload).json()
    assert 'private-pass' not in str(device)
    with Session() as db:
        assert 'private-pass' not in db.get(Device, device['id']).source_cipher
    response = client.post('/api/events', json={'type': '垃圾堆放', 'location': '测试道路东口', 'district': '屯溪区', 'device': device['id'], 'evidence': image, 'note': '现场发现'})
    assert response.status_code == 201
    row = response.json()
    invalid = client.post(f"/api/events/{row['id']}/transition", json={'status': '已结案', 'version': row['version']})
    assert invalid.status_code == 409
    assert client.post(f"/api/events/{row['id']}/transition", json={'status': '已驳回', 'version': row['version']}).status_code == 422
    for target, note in [('处置中', '已核实派单'), ('待核查', '清理完成'), ('已结案', '现场核查通过')]:
        old = row
        response = client.post(f"/api/events/{row['id']}/transition", json={'status': target, 'note': note, 'department': '环境卫生管理处', 'version': row['version']})
        assert response.status_code == 200, response.text
        row = response.json()
        assert row['status'] == target
        assert client.post(f"/api/events/{row['id']}/transition", json={'status': target, 'version': old['version']}).status_code == 409
    assert len(row['history']) == 3
    assert client.delete('/api/devices/' + device['id']).status_code == 200
    assert all(item['id'] != device['id'] for item in client.get('/api/devices').json())
    assert any(item['id'] == row['id'] for item in client.get('/api/events').json()['items'])
    assert client.post(f"/api/events/{row['id']}/report").status_code == 409  # unconfigured transport never reports success
    account = client.post('/api/users', json={'username': 'viewer', 'name': '只读人员', 'password': 'Readonly!12345', 'role': 'viewer'})
    assert account.status_code == 201
    with TestClient(app) as viewer:
        assert viewer.post('/api/login', json={'username': 'viewer', 'password': 'Readonly!12345'}).status_code == 200
        assert viewer.get('/api/bootstrap').status_code == 200
        assert viewer.post('/api/events', json={}).status_code == 403
        assert viewer.get('/api/users').status_code == 403
        assert viewer.post('/api/logout').status_code == 200
        assert viewer.get('/api/bootstrap').status_code == 401


def test_upload_validation_and_traversal(client):
    assert client.post('/api/uploads/video', files={'file': ('bad.mp4', b'not a video', 'video/mp4')}).status_code == 422
    assert client.post('/api/uploads/image', files={'file': ('bad.html', b'hello', 'text/html')}).status_code == 422
    assert client.post('/api/uploads/image', files={'file': ('bad.jpg', b'invalid image', 'image/jpeg')}).status_code == 422
    assert client.get('/api/streams/arbitrary/index.m3u8').status_code == 404
    assert client.post('/api/devices', json={'name': '恶意源', 'location': '测试', 'district': '屯溪区', 'protocol': 'HTTP', 'source': 'file:///C:/Windows/win.ini'}).status_code == 422


def test_deduplication_requires_identity_not_just_proximity(client):
    with Session.begin() as db:
        device = db.query(Device).first()
        body = {'type': '道路遗撒', 'location': '同一地点', 'district': '屯溪区', 'device': device.id, 'confidence': 93, 'source': 'AI 智能识别', 'track_id': 'target-1'}
        first, merged = services.create_case(db, body, 'test', True)
        assert not merged
        second, merged = services.create_case(db, body, 'test', True)
        assert merged and second.id == first.id
        third, merged = services.create_case(db, {**body, 'track_id': 'different-target'}, 'test', True)
        assert not merged and third.id != first.id


def test_backup_includes_database_and_key(client):
    import zipfile
    response = client.get('/api/backup')
    assert response.status_code == 200
    with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
        assert {'urban.db', 'secret.key'} <= set(archive.namelist())


def test_real_delivery_transport_and_receipt(client):
    import json
    import threading
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    received = []
    class Receiver(BaseHTTPRequestHandler):
        def do_POST(self):
            received.append((self.headers.get('Idempotency-Key'), json.loads(self.rfile.read(int(self.headers['Content-Length'])))))
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b'{"receipt":"accepted-local-test"}')
        def log_message(self, *args):
            pass
    server = ThreadingHTTPServer(('127.0.0.1', 0), Receiver)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        assert client.put('/api/config/reporting', json={'enabled': True, 'url': f'http://127.0.0.1:{server.server_port}/events', 'timeout': 5}).status_code == 200
        with Session() as db:
            identifier = db.query(Case).filter(Case.status == '已结案').first().id
        response = client.post('/api/events/' + identifier + '/report')
        assert response.status_code == 200
        delivery_id = response.json()['id']
        services.delivery_tick()
        with Session() as db:
            assert db.get(Delivery, delivery_id).state == 'succeeded'
            assert db.get(Case, identifier).data['reported']
        assert received[0][0] == delivery_id
        assert received[0][1]['id'] == identifier
        assert client.post('/api/events/' + identifier + '/report').json()['id'] == delivery_id
    finally:
        server.shutdown()
        server.server_close()
        client.put('/api/config/reporting', json={'enabled': False, 'url': '', 'timeout': 15})


def test_report_requeues_failed_delivery_with_original_id(client, monkeypatch):
    import threading
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    event = dispatched_event(client, '垃圾箱满溢')
    with Session.begin() as db:
        failed = Delivery(id=uid('UP'), event_id=event['id'], state='failed', attempts=5, last_error='network')
        db.add(failed)
        delivery_id = failed.id

    received = []
    class Receiver(BaseHTTPRequestHandler):
        def do_POST(self):
            self.rfile.read(int(self.headers.get('Content-Length', 0)))
            received.append(self.headers.get('Idempotency-Key'))
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b'{"receipt":"accepted"}')
        def log_message(self, *args):
            pass
    server = ThreadingHTTPServer(('127.0.0.1', 0), Receiver)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    original_config = services.config
    original_tick = services.delivery_tick

    def reporting_config(db, key):
        if key == 'reporting':
            return {'enabled': True, 'url': f'http://127.0.0.1:{server.server_port}/events', 'token': '', 'timeout': 5}
        return original_config(db, key)

    monkeypatch.setattr(services, 'config', reporting_config)
    monkeypatch.setattr(services, 'delivery_tick', lambda: None)
    try:
        response = client.post('/api/events/' + event['id'] + '/report')
        assert response.status_code == 200
        assert response.json() == {'id': delivery_id, 'state': 'queued'}
        with Session() as db:
            rows = db.query(Delivery).filter(Delivery.event_id == event['id']).all()
            assert len(rows) == 1
            assert rows[0].id == delivery_id
            assert rows[0].state == 'queued' and rows[0].attempts == 0 and rows[0].next_attempt == 0
        original_tick()
        assert received == [delivery_id]
        with Session() as db:
            assert db.get(Delivery, delivery_id).state == 'succeeded'
    finally:
        server.shutdown()
        server.server_close()


def test_report_reuses_oldest_failed_delivery_when_legacy_history_has_duplicates(client, monkeypatch):
    event = dispatched_event(client, '暴露垃圾')
    oldest_id, newest_id = uid('UP'), uid('UP')
    with Session.begin() as db:
        db.add_all([
            Delivery(id=oldest_id, event_id=event['id'], state='failed', attempts=5, created_at='2026-01-01T00:00:00+00:00'),
            Delivery(id=newest_id, event_id=event['id'], state='failed', attempts=5, created_at='2026-01-02T00:00:00+00:00'),
        ])

    original_config = services.config

    def reporting_config(db, key):
        if key == 'reporting':
            return {'enabled': True, 'url': 'http://127.0.0.1:9/events', 'token': '', 'timeout': 2}
        return original_config(db, key)

    monkeypatch.setattr(services, 'config', reporting_config)
    monkeypatch.setattr(services, 'delivery_tick', lambda: None)
    response = client.post('/api/events/' + event['id'] + '/report')
    assert response.status_code == 200
    assert response.json() == {'id': oldest_id, 'state': 'queued'}
    with Session() as db:
        rows = db.query(Delivery).filter(Delivery.event_id == event['id']).order_by(Delivery.id).all()
        assert len(rows) == 2
        assert {row.id for row in rows} == {oldest_id, newest_id}
        assert db.get(Delivery, oldest_id).state == 'queued'
        assert db.get(Delivery, newest_id).state == 'failed'


def test_backup_can_restore_into_empty_directory(client, tmp_path):
    import sqlite3
    import subprocess
    import sys
    from pathlib import Path
    archive = tmp_path / 'backup.zip'
    archive.write_bytes(client.get('/api/backup').content)
    target = tmp_path / 'restored'
    result = subprocess.run([sys.executable, str(Path(__file__).resolve().parents[1] / 'scripts' / 'restore.py'), str(archive), str(target)], capture_output=True)
    assert result.returncode == 0, result.stderr
    with sqlite3.connect(target / 'urban.db') as db:
        assert db.execute('PRAGMA integrity_check').fetchone()[0] == 'ok'
        assert db.execute('SELECT COUNT(*) FROM events').fetchone()[0] >= 1
        assert db.execute('SELECT COUNT(*) FROM sessions').fetchone()[0] == 0


def test_pdf_excel_exports(client):
    from openpyxl import load_workbook
    pdf = client.get('/api/reports/daily.pdf')
    assert pdf.status_code == 200
    assert pdf.content.startswith(b'%PDF-')
    excel = client.get('/api/reports/events.xlsx')
    assert excel.status_code == 200
    book = load_workbook(io.BytesIO(excel.content), data_only=False)
    assert book['事件明细'].max_row >= 2
    assert book['事件明细']['A1'].value == '事件编号'
    assert all(cell.data_type != 'f' for row in book['事件明细'] for cell in row)


def test_themes_are_saved_per_account(client):
    assert client.put('/api/preferences', json={'theme': 'dark'}).status_code == 200
    assert client.get('/api/preferences').json()['theme'] == 'dark'
    assert client.get('/api/bootstrap').json()['preferences'] == {'theme': 'dark', 'liquidGlass': False}
    assert client.put('/api/preferences', json={'liquidGlass': 'true'}).status_code == 422
    assert client.put('/api/preferences', json={'liquidGlass': True}).json() == {'theme': 'dark', 'liquidGlass': True}
    assert client.get('/api/bootstrap').json()['preferences']['liquidGlass'] is True
    assert client.put('/api/preferences', json={'theme': 'not-a-theme'}).status_code == 422
    with TestClient(app) as viewer:
        assert viewer.post('/api/login', json={'username': 'viewer', 'password': 'Readonly!12345'}).status_code == 200
        assert viewer.get('/api/preferences').json()['theme'] == 'light'
        assert viewer.put('/api/preferences', json={'theme': 'teal'}).status_code == 200
        assert viewer.get('/api/preferences').json() == {'theme': 'teal', 'liquidGlass': False}
    assert client.put('/api/preferences', json={'theme': 'light'}).json() == {'theme': 'light', 'liquidGlass': True}
    assert client.put('/api/preferences', json={'theme': 'dark', 'liquidGlass': False}).json() == {'theme': 'dark', 'liquidGlass': False}
    assert client.get('/api/preferences').json()['theme'] == 'dark'


@pytest.fixture
def cloud_receiver():
    import base64
    import json
    import threading
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    received = []
    controls = {'status': 200, 'content': {'events': []}}
    class Receiver(BaseHTTPRequestHandler):
        def do_GET(self):
            received.append({'path': self.path, 'authorization': self.headers.get('Authorization')})
            self.send_response(200)
            self.send_header('Content-Type', 'application/json')
            self.end_headers()
            self.wfile.write(b'{"data":[{"id":"test-vision"}]}')
        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
            image_uri = body['messages'][-1]['content'][-1]['image_url']['url']
            with Image.open(io.BytesIO(base64.b64decode(image_uri.split(',')[1]))) as image:
                dimensions = image.size
            received.append({'body': body, 'dimensions': dimensions, 'authorization': self.headers.get('Authorization'), 'path': self.path})
            self.send_response(controls['status'])
            self.send_header('Content-Type', 'application/json')
            self.end_headers()
            if controls['status'] == 200:
                content = controls['content']
                payload = {'choices': [{'message': {'content': json.dumps(content, ensure_ascii=False)}}], 'usage': {'prompt_tokens': 31, 'completion_tokens': 9}}
            else:
                payload = {'error': 'deliberate-provider-secret-not-for-user'}
            self.wfile.write(json.dumps(payload).encode())
        def log_message(self, *args):
            pass
    server = ThreadingHTTPServer(('127.0.0.1', 0), Receiver)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f'http://127.0.0.1:{server.server_port}/v1', received, controls
    server.shutdown()
    server.server_close()


def test_cloud_configuration_is_encrypted_and_requires_image_permission(client, cloud_receiver):
    from backend.store import Setting
    from backend.security import decrypt
    base, received, _ = cloud_receiver
    payload = {'provider': 'custom', 'base_url': base, 'model': 'test-vision', 'api_key': 'test-secret-for-local-mock', 'enabled': True, 'allow_images': False}
    assert client.put('/api/config/cloud_ai', json=payload).status_code == 409
    payload['enabled'] = False
    assert client.put('/api/config/cloud_ai', json=payload).status_code == 200
    with Session() as db:
        saved = db.get(Setting, 'cloud_ai').value
        assert saved['api_key'] != payload['api_key']
        assert decrypt(saved['api_key']) == payload['api_key']
    public = client.get('/api/bootstrap').json()['cloud_ai']
    assert public['has_key'] and 'api_key' not in public
    assert payload['api_key'] not in str(public)
    with TestClient(app) as viewer:
        viewer.post('/api/login', json={'username': 'viewer', 'password': 'Readonly!12345'})
        assert viewer.get('/api/bootstrap').json()['cloud_ai'] == {}
        assert viewer.post('/api/cloud/test', json={}).status_code == 403
    models = client.post('/api/cloud/models', json={})
    assert models.status_code == 200 and models.json()['models'] == ['test-vision']
    tested = client.post('/api/cloud/test', json={})
    assert tested.status_code == 200 and tested.json()['ok']
    assert received[-1]['dimensions'] == (32, 32)  # never an event or camera image
    assert received[-1]['authorization'] == 'Bearer ' + payload['api_key']
    assert received[-1]['path'] == '/v1/chat/completions'
    # An API address change cannot silently forward a previously saved credential.
    replacement = {**payload, 'base_url': base + '/changed', 'api_key': ''}
    assert client.put('/api/config/cloud_ai', json=replacement).status_code == 200
    assert not client.get('/api/bootstrap').json()['cloud_ai']['has_key']
    assert client.put('/api/config/cloud_ai', json={**payload, 'base_url': 'http://public.example/v1'}).status_code == 422


def test_cloud_errors_and_output_validation(client, cloud_receiver):
    from backend.cloud import CloudError, parse_result
    base, _, controls = cloud_receiver
    assert client.put('/api/config/cloud_ai', json={'base_url': base, 'model': 'test-vision', 'api_key': 'test-key', 'enabled': False}).status_code == 200
    controls['status'] = 401
    response = client.post('/api/cloud/test', json={})
    assert response.status_code == 502
    assert '鉴权失败' in response.json()['detail']
    assert 'deliberate-provider-secret' not in response.text
    with pytest.raises(CloudError):
        parse_result('pretend this is a detection', ['垃圾堆放'])
    rows = parse_result('{"events":[{"type":"垃圾堆放","confidence":0.95,"bbox":[0.1,0.2,0.6,0.8]},{"type":"未知类型","confidence":1},{"type":"垃圾堆放","confidence":90}]}', ['垃圾堆放'])
    assert len(rows) == 1 and rows[0]['bbox'] == [.1, .2, .6, .8]


@pytest.mark.parametrize('base,model,token_field', [
    ('https://api.openai.com/v1', 'gpt-4.1-mini', 'max_completion_tokens'),
    ('http://127.0.0.1:9999/v1', 'openai/gpt-5-test', 'max_completion_tokens'),
    ('http://127.0.0.1:9999/v1', 'custom-vision', 'max_tokens'),
])
def test_openai_vision_request_fields(monkeypatch, base, model, token_field):
    import httpx
    from backend import cloud
    original_client = httpx.Client
    requests = []

    def receive(request):
        import json
        requests.append((request, json.loads(request.content)))
        return httpx.Response(200, json={'choices': [{'message': {'content': '{"events":[]}'}}]})

    monkeypatch.setattr(cloud.httpx, 'Client', lambda **kwargs: original_client(transport=httpx.MockTransport(receive), **kwargs))
    settings = cloud.validate({'base_url': base, 'model': model, 'api_key': 'mock-openai-key'})
    assert cloud.connection_test(settings)['ok']
    request, body = requests[0]
    assert request.url.path == '/v1/chat/completions'
    assert request.headers['authorization'] == 'Bearer mock-openai-key'
    assert body['model'] == model and body[token_field] == settings['max_tokens']
    assert 'temperature' not in body
    assert ('max_tokens' in body) != ('max_completion_tokens' in body)
    assert body['messages'][-1]['content'][-1]['image_url']['url'].startswith('data:image/jpeg;base64,')


def test_cloud_detections_create_real_review_events(client, cloud_receiver, monkeypatch):
    from backend import cloud, detection
    from backend.store import DATA, DetectionJob, config, uid
    base, received, controls = cloud_receiver
    controls['content'] = {'events': [{'type': '垃圾堆放', 'confidence': .97, 'description': '测试画面中的堆放物', 'bbox': [.1, .2, .6, .8]}]}
    assert client.put('/api/config/cloud_ai', json={'base_url': base, 'model': 'test-vision', 'api_key': 'worker-test-key', 'enabled': True, 'allow_images': True, 'sample_interval': 5}).status_code == 200
    assert client.put('/api/config/ai', json={'engine': 'cloud', 'confidence': .8, 'interval': 2, 'categories': ['垃圾堆放']}).status_code == 200
    with Session.begin() as db:
        device = db.query(Device).first()
        job = DetectionJob(id=uid('AI'), device_id=device.id, state='queued', data={})
        db.add(job)
        settings, provider = config(db, 'ai'), config(db, 'cloud_ai')
        before = db.query(Case).count()
    def snapshot(_):
        path = DATA / 'evidence' / (uid('capture') + '.jpg')
        Image.new('RGB', (160, 100), '#77aacc').save(path)
        return path
    monkeypatch.setattr(detection.video, 'snapshot', snapshot)
    class OneFrame:
        def is_set(self):
            return False
        def wait(self, _):
            return True
    detection.run_cloud(job.id, device.id, settings, provider, '测试管理员', OneFrame())
    with Session() as db:
        result = db.get(DetectionJob, job.id)
        assert result.state == 'stopped' and result.data['frames'] == 1 and result.data['events'] == 1
        assert db.query(Case).count() == before + 1
        case = db.query(Case).order_by(Case.created_at.desc()).first()
        assert case.status == '待审核' and case.data['source'] == '云端视觉识别'
        assert case.data['boxes'] == [[16.0, 20.0, 96.0, 80.0]]
    # Revoked image permission must cause a job to stop before calling the provider.
    revoked = client.put('/api/config/cloud_ai', json={'allow_images': False})
    assert revoked.status_code == 200
    public = client.get('/api/bootstrap').json()['cloud_ai']
    assert not public['enabled'] and not public['allow_images']
    with Session.begin() as db:
        blocked = DetectionJob(id=uid('AI'), device_id=device.id, state='queued', data={})
        db.add(blocked)
    count_before = len(received)
    detection.run_cloud(blocked.id, device.id, settings, provider, '测试管理员', OneFrame())
    assert len(received) == count_before
    client.put('/api/config/ai', json={'engine': 'local', 'confidence': .8, 'interval': 2, 'categories': ['垃圾堆放']})


@pytest.mark.parametrize('value', ['http://[', 'https://', 'http://localhost:99999/v1', 'http://localhost:0/v1'])
def test_invalid_urls_return_validation_errors(client, value):
    assert client.put('/api/config/cloud_ai', json={'base_url': value, 'enabled': False}).status_code == 422
    assert client.put('/api/config/reporting', json={'url': value, 'enabled': False, 'timeout': 15}).status_code == 422
    assert client.put('/api/config/map', json={'tileUrl': value, 'latitude': 31, 'longitude': 117, 'zoom': 13}).status_code == 422
    assert client.post('/api/devices', json={'name': '地址验证', 'location': '测试道路', 'district': '屯溪区', 'protocol': 'HTTP', 'source': value}).status_code == 422


def test_malformed_origin_is_rejected(client):
    assert client.put('/api/preferences', json={'theme': 'light'}, headers={'Origin': 'http://['}).status_code == 403


def test_headless_admin_setup_does_not_overwrite_existing_accounts(tmp_path):
    import subprocess
    import sys
    from pathlib import Path
    script = Path(__file__).resolve().parents[1] / 'scripts/create-admin.py'
    command = [sys.executable, str(script), '--data-dir', str(tmp_path / 'server-data'), '--username', 'server-admin', '--password-stdin']
    password = 'HeadlessTest!24680'
    created = subprocess.run(command, input=(password + '\n').encode(), capture_output=True)
    assert created.returncode == 0, created.stderr
    repeated = subprocess.run(command, input=b'Replacement!24680\n', capture_output=True)
    assert repeated.returncode != 0
    assert password.encode() not in created.stdout + created.stderr
    import sqlite3
    from backend.security import verify_password
    with sqlite3.connect(tmp_path / 'server-data/urban.db') as db:
        assert db.execute('select count(*) from users').fetchone()[0] == 1
        assert verify_password(password, db.execute('select password from users').fetchone()[0])


def test_cli_backup_is_complete_and_can_restore(client, tmp_path):
    import hashlib
    import json
    import subprocess
    import sys
    import zipfile
    from pathlib import Path
    from backend.store import DATA
    root = Path(__file__).resolve().parents[1]
    output = tmp_path / 'business-backup.zip'
    result = subprocess.run([sys.executable, str(root / 'scripts/backup.py'), '--data-dir', str(DATA), '--output', str(output)], capture_output=True)
    assert result.returncode == 0, result.stderr
    with zipfile.ZipFile(output) as archive:
        assert archive.testzip() is None
        manifest = json.loads(archive.read('manifest.json'))['sha256']
        assert {'urban.db', 'secret.key'} <= set(manifest)
        assert all(hashlib.sha256(archive.read(name)).hexdigest() == digest for name, digest in manifest.items())
    restored = subprocess.run([sys.executable, str(root / 'scripts/restore.py'), str(output), str(tmp_path / 'restored-server')], capture_output=True)
    assert restored.returncode == 0, restored.stderr


def test_operator_reviewer_and_disabled_account_permissions(client):
    operator = client.post('/api/users', json={'username': 'permission-operator', 'name': '处置验收', 'password': 'PermissionTest!24680', 'role': 'operator'}).json()
    reviewer = client.post('/api/users', json={'username': 'permission-reviewer', 'name': '审核验收', 'password': 'PermissionTest!24680', 'role': 'reviewer'}).json()
    event = client.post('/api/events', json={'type': '垃圾堆放', 'location': '权限验收点', 'district': '屯溪区'}).json()
    with TestClient(app) as op, TestClient(app) as review:
        assert op.post('/api/login', json={'username': operator['username'], 'password': 'PermissionTest!24680'}).status_code == 200
        assert review.post('/api/login', json={'username': reviewer['username'], 'password': 'PermissionTest!24680'}).status_code == 200
        for account in (op, review):
            assert account.get('/api/users').status_code == 403
            assert account.get('/api/backup').status_code == 403
            assert account.put('/api/config/cloud_ai', json={}).status_code == 403
            assert account.post('/api/cloud/models', json={}).status_code == 403
        path = '/api/events/' + event['id'] + '/transition'
        dispatch = {'status': '处置中', 'note': '已核实', 'department': '环境卫生管理处', 'version': event['version']}
        assert op.post(path, json=dispatch).status_code == 403
        assigned = review.post(path, json=dispatch)
        assert assigned.status_code == 200
        feedback = op.post(path, json={'status': '待核查', 'note': '已清理', 'version': assigned.json()['version']})
        assert feedback.status_code == 200
        finish = {'status': '已结案', 'note': '核查通过', 'version': feedback.json()['version']}
        assert op.post(path, json=finish).status_code == 403
        assert review.post(path, json=finish).status_code == 200
        assert client.patch('/api/users/' + operator['id'], json={'active': False}).status_code == 200
        assert op.get('/api/session').status_code == 401


def test_huangshan_administrative_region_and_existing_configuration(client):
    with Session.begin() as db:
        settings = db.get(Setting, 'settings')
        settings.value = {**settings.value, 'city': '合肥市', 'districts': ['庐阳区'], 'department': '验收管理单位'}
        map_settings = db.get(Setting, 'map')
        map_settings.value = {**map_settings.value, 'latitude': 31.86, 'longitude': 117.28, 'zoom': 12}
    init_db()
    data = client.get('/api/bootstrap').json()
    assert data['settings']['city'] == '黄山市'
    districts = data['settings']['districts_by_city']
    assert districts['黄山市'] == ['屯溪区', '黄山区', '徽州区', '歙县', '休宁县', '黟县', '祁门县']
    assert districts['芜湖市'] == ['镜湖区', '弋江区', '鸠江区', '湾沚区', '繁昌区', '南陵县', '无为市']
    assert data['settings']['districts'] == districts['黄山市'] + districts['芜湖市']
    assert data['settings']['department'] == '验收管理单位'
    assert (data['map']['latitude'], data['map']['longitude'], data['map']['zoom']) == (29.715, 118.338, 12)

    event = {'type': '暴露垃圾', 'location': '行政区划验收点', 'district': '庐阳区'}
    device = {'name': '行政区划验收设备', 'location': '行政区划验收点', 'district': '庐阳区'}
    assert client.post('/api/events', json=event).status_code == 422
    assert client.post('/api/devices', json=device).status_code == 422
    assert client.post('/api/events', json={**event, 'district': '祁门县'}).status_code == 201
    assert client.post('/api/devices', json={**device, 'district': '黟县'}).status_code == 201
    assert client.post('/api/events', json={**event, 'district': '镜湖区'}).status_code == 201
    assert client.post('/api/devices', json={**device, 'district': '无为市'}).status_code == 201


def test_media_receiver_automatically_enrolls_phone_once(monkeypatch):
    from backend import media_receiver
    from backend.store import Device, hide
    from sqlalchemy import select

    stream = {
        'name': 'patrol-00aabb2233cc',
        'online': True,
        'source': {'type': 'rtmpConn', 'id': '0ddc9354-3418-4b62-93a1-ed894cb31719'},
    }
    monkeypatch.setattr(media_receiver, 'receiver_paths', lambda: [stream, {**stream, 'name': 'patrol-01'}])
    media_receiver.enroll_online_phones()
    media_receiver.enroll_online_phones()
    with Session.begin() as db:
        matches = media_receiver.linked_devices(db, 8554)
        attached = matches[stream['name']]
        assert 'patrol-01' not in matches or matches['patrol-01']['id'] != attached['id']
        assert db.get(Device, attached['id']).data['type'] == '电动车巡查'
        assert len([device for device in db.scalars(select(Device)) if device.data['name'] == attached['name']]) == 1
        hide(db, Device, attached['id'])
    media_receiver.enroll_online_phones()
    with Session() as db:
        assert stream['name'] not in media_receiver.linked_devices(db, 8554)
        assert media_receiver.linked_devices(db, 8554, include_hidden=True)[stream['name']]['id'] == attached['id']


def test_storage_cleanup_retention_and_confirmation(client, tmp_path, monkeypatch):
    import os
    import time
    import zipfile

    from backend import storage
    from backend.store import Recording

    data = tmp_path.resolve()
    (data / 'backups').mkdir()
    monkeypatch.setattr(storage, 'DATA', data)
    now = time.time()
    folder = data / 'recordings' / 'SB-9999999999999999' / 'REC-9999999999999999'
    folder.mkdir(parents=True)
    old_name, recent_name, scheduled_name = (folder / f'clip-{index:06d}.mp4' for index in range(3))

    def add_recording(path, days):
        ended = now - days * storage.DAY
        path.write_bytes(b'mp4-fixture')
        os.utime(path, (ended, ended))
        with Session.begin() as db:
            db.add(Recording(id='VOD-' + path.stem, device_id=folder.parent.name, device_name='留存测试',
                             path=path.relative_to(data).as_posix(), started_at=ended-10, ended_at=ended, size=11))

    add_recording(old_name, 32)
    add_recording(recent_name, 30)
    old_backup, keep_backup = (data / 'backups' / f'urban-backup-2000010{day}-010000.zip' for day in (1, 2))
    for index, path in enumerate((old_backup, keep_backup)):
        with zipfile.ZipFile(path, 'w') as archive:
            archive.writestr('urban.db', b'database-fixture')
            archive.writestr('secret.key', b'key-fixture')
        elapsed = now - (40 - index) * storage.DAY
        os.utime(path, (elapsed, elapsed))
    unrelated = data / 'backups' / 'operator-created.db'
    unrelated.write_bytes(b'leave-alone')
    os.utime(unrelated, (now - 60 * storage.DAY,) * 2)
    policy = {**storage.DEFAULT_POLICY, 'backup_days': 5}
    assert client.put('/api/storage', json={**policy, 'recording_days': 0}).status_code == 422
    assert client.put('/api/storage', json={**policy, 'recording_days': 1}).status_code == 200
    assert client.get('/api/storage/cleanup').json()['items']['recordings']['count'] == 2
    assert client.put('/api/storage', json=policy).status_code == 200

    preview = client.get('/api/storage/cleanup').json()
    assert preview['items']['recordings']['count'] == 1
    assert preview['items']['backups']['count'] == 1
    assert old_name.exists() and old_backup.exists()
    assert client.post('/api/storage/cleanup', json={**preview, 'at': now - 1000}).status_code == 409
    response = client.post('/api/storage/cleanup', json=preview)
    assert response.status_code == 200
    assert response.json()['items'] == preview['items']
    assert not old_name.exists() and not old_backup.exists()
    assert recent_name.exists() and keep_backup.exists() and unrelated.exists()
    with Session() as db:
        assert db.get(Recording, 'VOD-' + old_name.stem) is None

    add_recording(scheduled_name, 32)
    storage.run_scheduled_cleanup()
    assert scheduled_name.exists()
    assert client.put('/api/storage', json={**policy, 'automatic': True}).status_code == 200
    storage.run_scheduled_cleanup()
    assert not scheduled_name.exists()
    assert recent_name.exists() and keep_backup.exists()
    assert client.get('/api/system').json()['storage']['lastCleanup'] >= now




def test_history_cleanup_accepts_open_records_without_cascading(client):
    from backend.store import DetectionJob, RemovedItem

    url = '/api/history/cleanup'
    payload = {'scopes': ['events'], 'record_id': 'HIST-active'}
    anonymous = TestClient(app)
    try:
        assert anonymous.post(url + '/preview', json=payload).status_code == 401
        assert anonymous.post(url, json={'preview_token': 'invalid'}).status_code == 401
    finally:
        anonymous.close()
    assert client.post(url + '/preview', json={'scopes': []}).status_code == 422
    assert client.post(url + '/preview', json={**payload, 'scopes': ['events', 'audit']}).status_code == 422

    with Session.begin() as db:
        db.add_all([
            Case(id='HIST-active', status='处置中', kind='暴露垃圾', district='镜湖区', data={}),
            Case(id='HIST-pending', status='待审核', kind='暴露垃圾', district='屯溪区', data={}),
            Delivery(id='HIST-queued', event_id='HIST-active', state='queued'),
            DetectionJob(id='HIST-running', device_id='SB-QA', state='running'),
        ])
    preview = client.post(url + '/preview', json=payload).json()
    assert preview['counts'] == {'events': 1, 'deliveries': 0, 'detection_jobs': 0, 'audit': 0}
    assert any(item['id'] == 'HIST-active' for item in client.get('/api/events').json()['items'])
    result = client.post(url, json={'preview_token': preview['preview_token']})
    assert result.status_code == 200 and result.json()['retained'] == 1
    assert all(item['id'] != 'HIST-active' for item in client.get('/api/events').json()['items'])
    assert client.post(url, json={'preview_token': preview['preview_token']}).status_code == 409
    with Session() as db:
        assert db.get(Case, 'HIST-active') is not None
        assert db.get(Delivery, 'HIST-queued') is not None
        assert db.get(RemovedItem, ('deliveries', 'HIST-queued')) is None
        assert db.get(Case, 'HIST-pending') is not None

    active_job = client.post(url + '/preview', json={'scopes': ['detection_jobs'], 'record_id': 'HIST-running'}).json()
    assert active_job['counts']['detection_jobs'] == 1
    assert client.post(url, json={'preview_token': active_job['preview_token']}).json()['retained'] == 1
    assert all(job['id'] != 'HIST-running' for job in client.get('/api/detection').json())

    expired_scope = client.post(url + '/preview', json={'scopes': ['events'], 'record_id': 'HIST-pending'}).json()
    with Session.begin() as db:
        db.delete(db.get(Case, 'HIST-pending'))
    assert client.post(url, json={'preview_token': expired_scope['preview_token']}).status_code == 409


def test_storage_items_protect_references_and_preview_snapshot(client, tmp_path, monkeypatch):
    import time
    from types import SimpleNamespace

    from backend import detection, storage, video

    data = tmp_path.resolve()
    monkeypatch.setattr(storage, 'DATA', data)

    def asset(group, name, kind, old=True):
        file = data / group / name
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_bytes(b'test-fixture')
        if old:
            os.utime(file, (time.time() - 1200,) * 2)
        return (Asset(id=uid('FILE'), filename=name, path=file.relative_to(data).as_posix(),
                      kind=kind, size=file.stat().st_size, sha256='qa'), file)

    unused, unused_file = asset('uploads', 'unused-video.mp4', 'video')
    linked, linked_file = asset('uploads', 'linked-video.mp4', 'video')
    active_source, active_file = asset('uploads', 'active-video.mp4', 'video')
    recent, recent_file = asset('uploads', 'recent-video.mp4', 'video', old=False)
    referenced, referenced_file = asset('evidence', 'referenced.jpg', 'image')
    orphan, orphan_file = asset('evidence', 'unused.jpg', 'image')
    configured, configured_file = asset('models', 'configured.pt', 'model')
    running, running_file = asset('models', 'running.pt', 'model')
    inactive, inactive_file = asset('models', 'unused.pt', 'model')
    case_id, device_id = 'STORAGE-EVIDENCE', uid('SB')
    with Session.begin() as db:
        db.add_all((unused, linked, active_source, recent, referenced, orphan, configured, running, inactive))
        db.add(Case(id=case_id, kind='垃圾堆放', status='待审核', data={
            'duplicates': [{'evidence': '/api/assets/' + referenced.id}],
        }))
        db.add(Device(id=device_id, data={'asset_id': linked.id}))
        ai = db.get(Setting, 'ai')
        previous_ai = dict(ai.value)
        ai.value = {**ai.value, 'model_id': configured.id}
    monkeypatch.setitem(detection.running, 'QA-MODEL', {'asset_ids': {running.id}})

    active_id, inactive_id = 'SB-'+'1'*16, 'SB-'+'2'*16
    active_segment = data / 'streams' / active_id / 'seg000001.ts'
    inactive_segment = data / 'streams' / inactive_id / 'seg000001.ts'
    for segment in (active_segment, inactive_segment):
        segment.parent.mkdir(parents=True)
        segment.write_bytes(b'cache')
    monkeypatch.setitem(video.processes, active_id, SimpleNamespace(poll=lambda: None, args=['ffmpeg', '-i', str(active_file)]))
    secret = data / 'secret.key'
    secret.write_bytes(b'test-secret')

    def preview(group, name=''):
        response = client.get(f'/api/storage/items/{group}/cleanup', params={'q': name})
        assert response.status_code == 200
        return response.json()

    def apply(previous):
        return client.post('/api/storage/items/cleanup', json={'preview_token': previous['preview_token']})

    try:
        before = preview('uploads', unused.filename)
        assert before['count'] == 1 and before['retained'] == 0
        with Session.begin() as db:
            db.get(Device, device_id).data = {'asset_id': unused.id}
        assert apply(before).status_code == 409
        assert unused_file.exists()
        with Session.begin() as db:
            db.get(Device, device_id).data = {'asset_id': linked.id}

        for group, candidate in (('uploads', unused_file), ('evidence', orphan_file),
                                 ('models', inactive_file), ('streams', inactive_segment),
                                 ('uploads', recent_file)):
            check = preview(group)
            assert check['count'] >= 1
            selected = next(item for item in check['files'] if item['name'] == candidate.name and not item['retained'])
            assert apply(selected).json() == {'group': group, 'count': 1, 'bytes': selected['bytes'], 'skipped': 0, 'retained': 0}
            assert not candidate.exists()
            assert apply(selected).status_code == 409

        for group, candidate in (('uploads', linked_file), ('evidence', referenced_file),
                                 ('models', configured_file), ('streams', active_segment)):
            check = preview(group)
            selected = next(item for item in check['files'] if item['name'] == candidate.name and item['retained'])
            assert apply(selected).json() == {'group': group, 'count': 1, 'bytes': 0, 'skipped': 0, 'retained': 1}
            assert candidate.exists()
        assert preview('uploads', linked.filename)['count'] == 0
        assert preview('other')['preview_token'] is None and secret.is_file()
        assert all(file.exists() for file in (linked_file, active_file, referenced_file,
                                              configured_file, running_file, active_segment))
        with Session() as db:
            assert db.get(Asset, unused.id) is None
            assert db.get(Asset, orphan.id) is None
            assert db.get(Asset, linked.id) is not None
    finally:
        with Session.begin() as db:
            db.get(Setting, 'ai').value = previous_ai



def test_mobile_location_binding_updates_and_revocation(client):
    import time

    client.post('/api/login', json={'username': 'admin', 'password': 'SecureTest!1028'})
    device = client.post('/api/devices', json={
        'name': '手机实时定位验收', 'location': '原登记位置', 'district': '屯溪区',
        'type': '手机巡查', 'protocol': 'RTSP', 'source': 'rtsp://127.0.0.1:8554/patrol-gps-test',
    }).json()
    route = f"/api/devices/{device['id']}/mobile-location-token"
    issued = client.post(route)
    assert issued.status_code == 200, issued.text
    token = issued.json()['token']
    headers = {'Authorization': 'Bearer ' + token}
    first = {'latitude': 29.7141, 'longitude': 118.3381, 'accuracy': 7.5,
             'captured_at': time.time() - 2, 'stream': 'patrol-gps-test'}

    assert client.post('/api/mobile-location', json=first).status_code == 401
    assert client.post('/api/mobile-location', json=first, headers={
        'Authorization': 'Bearer ' + token + 'wrong'}).status_code == 401
    response = client.post('/api/mobile-location', json=first, headers=headers)
    assert response.status_code == 200 and response.json()['applied']

    latest = next(d for d in client.get('/api/devices').json() if d['id'] == device['id'])
    assert latest['latitude'] == first['latitude'] and latest['longitude'] == first['longitude']
    assert latest['coordinate_system'] == 'WGS84' and latest['location_accuracy'] == 7.5
    assert latest['location'] == '原登记位置' and latest['district'] == '屯溪区'
    assert latest['location_updated_at']
    assert token not in client.get('/api/bootstrap').text

    older = {**first, 'latitude': 30.0, 'captured_at': first['captured_at'] - 1}
    assert client.post('/api/mobile-location', json=older, headers=headers).json()['applied'] is False
    second = {**first, 'longitude': 118.3392, 'captured_at': time.time()}
    assert client.post('/api/mobile-location', json=second, headers=headers).json()['applied']
    assert client.post('/api/mobile-location', json={**second, 'stream': 'other-phone'}, headers=headers).status_code == 409
    assert client.post('/api/mobile-location', json={**second, 'latitude': 91}, headers=headers).status_code == 422
    assert client.post('/api/mobile-location', json={**second, 'accuracy': -1}, headers=headers).status_code == 422
    assert client.post('/api/mobile-location', json={**second, 'captured_at': time.time() - 3600}, headers=headers).status_code == 422

    replacement = client.post(route).json()['token']
    assert client.post('/api/mobile-location', json=second, headers=headers).status_code == 401
    active = {'Authorization': 'Bearer ' + replacement}
    assert client.post('/api/mobile-location', json={**second, 'captured_at': time.time()}, headers=active).status_code == 200
    assert client.delete(route).status_code == 200
    assert client.post('/api/mobile-location', json=second, headers=active).status_code == 401

    final = client.post(route).json()['token']
    assert client.delete('/api/devices/' + device['id']).status_code == 200
    assert client.post('/api/mobile-location', json=second, headers={
        'Authorization': 'Bearer ' + final}).status_code == 404
    assert client.post(route).status_code == 404


def test_mobile_location_tokens_require_administrator(client):
    from backend.security import password_hash
    from backend.store import User

    with Session.begin() as db:
        viewer = User(id=uid('U'), username='location-viewer', password=password_hash('LocationViewer!2026'),
                      name='定位查看账号', role='viewer')
        db.add(viewer)
    client.post('/api/login', json={'username': 'location-viewer', 'password': 'LocationViewer!2026'})
    assert client.post('/api/devices/unknown/mobile-location-token').status_code == 403
    assert client.delete('/api/devices/unknown/mobile-location-token').status_code == 403
    client.post('/api/login', json={'username': 'admin', 'password': 'SecureTest!1028'})



def test_event_views_beyond_bootstrap_window(client):
    from datetime import timedelta, timezone

    from openpyxl import load_workbook
    from sqlalchemy import insert
    from backend.store import beijing, hide

    if client.get('/api/health').json()['setupRequired']:
        assert client.post('/api/setup', json={
            'username': 'admin', 'password': 'SecureTest!1028', 'name': '验收管理员',
        }).status_code == 200
    elif client.get('/api/session').status_code != 200:
        assert client.post('/api/login', json={'username': 'admin', 'password': 'SecureTest!1028'}).status_code == 200
    assert client.get('/api/events/summary').status_code == 200
    baseline = client.get('/api/events/summary').json()
    midnight = beijing().replace(hour=0, minute=0, second=0, microsecond=0)
    old = (midnight - timedelta(days=30)).astimezone(timezone.utc).isoformat()
    recent = (midnight + timedelta(minutes=1)).astimezone(timezone.utc).isoformat()
    finished = (midnight + timedelta(minutes=2)).strftime('%Y-%m-%d %H:%M:%S')
    cases = [
        {'id': f'QA-SCALE-{i:05}', 'kind': '暴露垃圾', 'status': '待审核',
         'district': '歙县', 'device': '', 'created_at': recent,
         'data': {'location': '规模测试批次', 'history': [], 'confidence': 90}}
        for i in range(5100)
    ]
    cases.extend([
        {**cases[0], 'id': 'QA-SCALE-OLD-OPEN', 'created_at': old,
         'data': {'location': '旧记录测试100%路段', 'history': [], 'confidence': 0, 'duplicateCount': 2}},
        {**cases[0], 'id': 'QA-SCALE-OLD-CLOSED', 'created_at': old, 'status': '已结案',
         'data': {'location': '旧记录测试其他路段', 'history': [{'time': finished}], 'confidence': 0,
                  'latitude': 29.71, 'longitude': 118.34}},
        {**cases[0], 'id': 'QA-SCALE-HIDDEN', 'created_at': old,
         'data': {'location': '旧记录测试100%路段', 'history': [], 'confidence': 0}},
    ])
    with Session.begin() as db:
        db.execute(insert(Case), cases)
        hide(db, Case, 'QA-SCALE-HIDDEN')

    summary = client.get('/api/events/summary').json()
    assert summary['total'] == baseline['total'] + 5102
    assert summary['by_status']['待审核'] == baseline['by_status'].get('待审核', 0) + 5101
    assert summary['by_kind']['暴露垃圾'] == baseline['by_kind'].get('暴露垃圾', 0) + 5102
    assert summary['trend'][-1]['found'] == baseline['trend'][-1]['found'] + 5100
    assert summary['trend'][-1]['closed'] == baseline['trend'][-1]['closed'] + 1

    compact = client.get('/api/bootstrap', params={'compact': True}).json()
    assert compact['events'] == compact['deliveries'] == []
    request = {'view': 'table', 'q': '旧记录测试100%', 'kind': '暴露垃圾', 'district': '歙县', 'size': 8}
    results = client.get('/api/events', params=request).json()
    assert results['total'] == 1
    assert results['items'][0]['id'] == 'QA-SCALE-OLD-OPEN'
    export = client.get('/api/events/export.csv', params=request)
    assert export.status_code == 200
    assert export.text.count('\n') == 2
    assert 'QA-SCALE-OLD-OPEN' in export.text and old not in export.text
    assert beijing(old).strftime('%Y-%m-%d %H:%M:%S') in export.text

    focus = client.get('/api/events', params={
        'view': 'review', 'status': '待审核', 'size': 20, 'focus': 'QA-SCALE-OLD-OPEN',
    }).json()
    assert focus['page'] > 250
    assert 'QA-SCALE-OLD-OPEN' in {item['id'] for item in focus['items']}
    first_two = [client.get('/api/events', params={
        'view': 'review', 'status': '待审核', 'q': '规模测试批次', 'size': 20, 'page': page,
    }).json() for page in (1, 2)]
    first, second = ([item['id'] for item in result['items']] for result in first_two)
    assert first[0] == 'QA-SCALE-05099' and second[0] == 'QA-SCALE-05079'
    assert not (set(first) & set(second))

    for view, record in (
        ('dedup', 'QA-SCALE-OLD-OPEN'),
        ('upload', 'QA-SCALE-OLD-CLOSED'),
        ('map', 'QA-SCALE-OLD-CLOSED'),
    ):
        params = {'view': view, 'size': 200}
        if view != 'map':
            params['q'] = record
        result = client.get('/api/events', params=params).json()
        assert record in {item['id'] for item in result['items']}

    dashboard = client.get('/api/events', params={'view': 'dashboard', 'size': 8, 'status': '已结案'}).json()
    assert len(dashboard['items']) == 8
    assert len(dashboard['queue']) <= 5
    assert all(item['status'] == '已结案' for item in dashboard['queue'])

    excel = client.get('/api/reports/events.xlsx')
    assert excel.status_code == 200
    workbook = load_workbook(io.BytesIO(excel.content), read_only=True)
    try:
        archived = [row for row in workbook['事件明细'].values if row[0] == 'QA-SCALE-OLD-OPEN']
        assert len(archived) == 1 and archived[0][8] == '0'
        status_totals = dict(list(workbook['统计汇总'].values)[1:])
        assert sum(status_totals.values()) == summary['total']
    finally:
        workbook.close()

    pdf = client.get('/api/reports/daily.pdf')
    assert pdf.status_code == 200 and pdf.content.startswith(b'%PDF-')
