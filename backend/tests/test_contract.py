import logging
import os
import subprocess
import base64
import zipfile
from io import BytesIO
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.exc import ProgrammingError
from sqlalchemy.orm import Session

from app.db import release_head
from app.main import app, http_error, trace, validation_error
from fastapi.exceptions import RequestValidationError
from starlette.exceptions import HTTPException as StarletteHTTPException


def test_offline_contract(monkeypatch, caplog):
    monkeypatch.setenv('DATABASE_URL', 'postgresql://api:secret-marker@127.0.0.1:1/test')
    with TestClient(app) as client, caplog.at_level(logging.INFO, logger='uvicorn.error'):
        for path, code in [('health/live', 200), ('health/ready', 503), ('status', 503),
                           ('private-marker', 404)]:
            res = client.get('/api/v1/' + path + '?token=private-marker',
                             headers={'X-Request-ID': 'private-marker'})
            assert res.status_code == code
            assert res.headers['X-Request-ID'] == res.json()['request_id'] != 'private-marker'
            assert 'secret-marker' not in res.text
        logs = [r.getMessage() for r in caplog.records if r.name == 'uvicorn.error']
        assert any('route=<unmatched>' in line for line in logs)
        assert not any('marker' in line for line in logs)


def test_error_contract():
    demo = FastAPI(exception_handlers={StarletteHTTPException: http_error,
                                       RequestValidationError: validation_error})
    demo.middleware('http')(trace)

    @demo.get('/example')
    def example(code: int):
        raise HTTPException(code, 'secret-marker')

    with TestClient(demo) as client:
        for code, expected in [(409, 'conflict'), (429, 'rate_limited')]:
            res = client.get('/example', params={'code': code})
            assert res.status_code == code and res.json()['error']['code'] == expected
            assert 'secret-marker' not in res.text
        res = client.get('/example?code=secret-marker')
        assert res.status_code == 422 and 'secret-marker' not in res.text
        assert res.json()['error']['fields'][0]['loc'] == ['query', 'code']


@pytest.fixture
def test_urls():
    urls = [os.getenv(name) for name in ('TEST_MIGRATION_URL', 'TEST_API_URL')]
    if not all(urls):
        pytest.skip('requires isolated compose.test.yaml database')
    assert urls == [f'postgresql+psycopg://{role}@db/aems_test' for role in ('migrator', 'app_runtime')]
    return urls


def test_postgres_lifecycle(test_urls, monkeypatch):
    migration_url, api_url = test_urls
    monkeypatch.setenv('DATABASE_URL', api_url)
    engine = create_engine(migration_url)
    try:
        # Refuse to mutate anything but the fresh, disposable test volume.
        assert not inspect(engine).get_table_names()
        with TestClient(app) as client:
            def assert_gate(expected):
                assert client.get('/api/v1/health/live').status_code == 200
                for route in ('health/ready', 'status'):
                    assert client.get('/api/v1/' + route).status_code == expected

            assert_gate(503)
            head = release_head()
            for _ in range(2):
                subprocess.run(['alembic', 'upgrade', 'head'], check=True,
                               env={**os.environ, 'DATABASE_URL': migration_url})
                # Production's migrate job grants the readiness probe separately.
                with engine.begin() as conn:
                    conn.execute(text('GRANT SELECT ON public.alembic_version TO app_runtime'))
                assert_gate(200)
            assert {'alembic_version', 'admin_user', 'admin_session', 'audit_log',
                    'branch', 'dict_item', 'member', 'member_branch',
                    'event', 'event_registration', 'event_checkin', 'event_tool',
                    'lottery_background', 'lottery_prize', 'lottery_draw', 'lottery_winner',
                    'import_batch', 'import_row'} <= set(inspect(engine).get_table_names())
            with engine.begin() as conn:
                assert conn.scalars(text('SELECT version_num FROM alembic_version')).all() == [head]
                conn.execute(text("UPDATE alembic_version SET version_num='other'"))
            assert_gate(503)
            with engine.begin() as conn:
                conn.execute(text('UPDATE alembic_version SET version_num=:head'), {'head': head})
            assert_gate(200)
            with app.state.engine.connect() as conn:
                assert not conn.scalar(text("SELECT has_schema_privilege(current_user,'public','CREATE')"))
                assert conn.scalar(text('SHOW lock_timeout')) == '2s'
            check_account_contract(engine, app.state.engine)
    finally:
        engine.dispose()


def concurrent_ops(owner, command, password):
    from app.ops import operate

    start = Barrier(2)

    def worker(index):
        with Session(owner) as db, db.begin():
            db.connection()  # Each worker holds its own connection before either starts.
            start.wait(timeout=10)
            return operate(db, command, 'root', password + str(index), f'TEST_{command}_{index}')

    with ThreadPoolExecutor(max_workers=2) as pool:
        return [pool.submit(worker, index) for index in range(2)]


def xlsx_bytes(headers, rows):
    def col_letter(index):
        result = []
        while index > 0:
            index, remainder = divmod(index - 1, 26)
            result.append(chr(65 + remainder))
        return ''.join(reversed(result))

    def xml_escape(value):
        text_value = '' if value is None else str(value)
        return (text_value.replace('&', '&amp;').replace('<', '&lt;')
                .replace('>', '&gt;').replace('"', '&quot;').replace("'", '&apos;'))

    def sheet_xml(items):
        xml_rows = []
        for row_no, values in enumerate(items, start=1):
            cells = []
            for col_no, value in enumerate(values, start=1):
                ref = f'{col_letter(col_no)}{row_no}'
                if isinstance(value, (int, float)):
                    cells.append(f'<c r="{ref}"><v>{value}</v></c>')
                else:
                    cells.append(f'<c r="{ref}" t="inlineStr"><is><t>{xml_escape(value)}</t></is></c>')
            xml_rows.append(f'<row r="{row_no}">{"".join(cells)}</row>')
        return f'''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">
  <sheetData>
    {''.join(xml_rows)}
  </sheetData>
</worksheet>'''

    files = {
        '[Content_Types].xml': '''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
  <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
  <Default Extension="xml" ContentType="application/xml"/>
  <Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>
  <Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>
  <Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>
  <Override PartName="/docProps/core.xml" ContentType="application/vnd.openxmlformats-package.core-properties+xml"/>
  <Override PartName="/docProps/app.xml" ContentType="application/vnd.openxmlformats-officedocument.extended-properties+xml"/>
</Types>''',
        '_rels/.rels': '''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>
  <Relationship Id="rId2" Type="http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties" Target="docProps/core.xml"/>
  <Relationship Id="rId3" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/extended-properties" Target="docProps/app.xml"/>
</Relationships>''',
        'docProps/app.xml': '''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Properties xmlns="http://schemas.openxmlformats.org/officeDocument/2006/extended-properties"
 xmlns:vt="http://schemas.openxmlformats.org/officeDocument/2006/docPropsVTypes">
  <Application>Microsoft Excel</Application>
</Properties>''',
        'docProps/core.xml': '''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties"
 xmlns:dc="http://purl.org/dc/elements/1.1/"
 xmlns:dcterms="http://purl.org/dc/terms/"
 xmlns:dcmitype="http://purl.org/dc/dcmitype/"
 xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">
  <dc:title>AEMS Test Workbook</dc:title>
</cp:coreProperties>''',
        'xl/workbook.xml': '''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"
 xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">
  <sheets>
    <sheet name="模板" sheetId="1" r:id="rId1"/>
  </sheets>
</workbook>''',
        'xl/_rels/workbook.xml.rels': '''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>
  <Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>
</Relationships>''',
        'xl/styles.xml': '''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">
  <fonts count="1"><font><sz val="11"/><name val="Calibri"/></font></fonts>
  <fills count="1"><fill><patternFill patternType="none"/></fill></fills>
  <borders count="1"><border/></borders>
  <cellStyleXfs count="1"><xf/></cellStyleXfs>
  <cellXfs count="1"><xf xfId="0"/></cellXfs>
</styleSheet>''',
        'xl/worksheets/sheet1.xml': sheet_xml([tuple(headers), *[tuple(row) for row in rows]])
    }
    stream = BytesIO()
    with zipfile.ZipFile(stream, 'w', compression=zipfile.ZIP_DEFLATED) as zipped:
        for path, content in files.items():
            zipped.writestr(path, content)
    return stream.getvalue()


def check_account_contract(owner, runtime):
    from app.accounts import build_router, hasher
    from app.bootstrap import DEFAULT_SUPER_PASSWORD, DEFAULT_SUPER_REASON, DEFAULT_SUPER_USERNAME, seed_default_super_admin
    from app.members import build_router as build_member_router
    from app.events import build_router as build_event_router
    from app.lottery import build_router as build_lottery_router
    from app.imports import build_router as build_import_router
    from app.ops import operate
    from app.main import database_error
    from sqlalchemy.exc import SQLAlchemyError

    with Session(owner) as db, db.begin():
        created, actor = seed_default_super_admin(db)
    assert created
    with Session(owner) as db:
        seeded = db.execute(text("""SELECT id, username, role, enabled, must_change_password, password_hash
            FROM admin_user WHERE id=:id"""), {'id': actor}).mappings().one()
        assert seeded['username'] == DEFAULT_SUPER_USERNAME
        assert seeded['role'] == 'SUPER' and seeded['enabled'] and seeded['must_change_password']
        assert hasher.verify(seeded['password_hash'], DEFAULT_SUPER_PASSWORD)
        audit = db.execute(text("""SELECT action, reason FROM audit_log
            WHERE target_id=:id ORDER BY id DESC LIMIT 1"""), {'id': actor}).mappings().one()
        assert audit == {'action': 'ops.init', 'reason': DEFAULT_SUPER_REASON}
    with Session(owner) as db, db.begin():
        created, same_actor = seed_default_super_admin(db)
    assert not created and same_actor == actor
    with Session(owner) as db, db.begin():
        db.execute(text('DELETE FROM audit_log WHERE target_id=:id AND reason=:reason'),
                        {'id': actor, 'reason': DEFAULT_SUPER_REASON})
        db.execute(text('DELETE FROM admin_user WHERE id=:id'), {'id': actor})

    password = 'Temporary-fixture-only-29'
    init = concurrent_ops(owner, 'init', password)
    successes = [f.result() for f in init if f.exception() is None]
    assert len(successes) == 1
    with pytest.raises(ValueError, match='Already initialized'):
        next(f for f in init if f.exception() is not None).result()
    with Session(owner) as db:
        actor = db.scalars(text("SELECT id FROM admin_user WHERE role='SUPER'")).one()
        assert db.scalars(text("SELECT request_id FROM audit_log WHERE action='ops.init'")).all() == successes
    with Session(runtime) as db, pytest.raises(ValueError, match='migration owner'):
        operate(db, 'recover', 'root', password, 'TEST_DENIED')

    demo = FastAPI(exception_handlers={SQLAlchemyError: database_error})
    demo.state.engine, demo.state.head = runtime, release_head()
    demo.middleware('http')(trace)
    demo.include_router(build_router(lambda: actor, lambda: actor))
    with TestClient(demo) as client:
        body = {'username': 'helper', 'password': password}
        res = client.post('/admins', json=body)
        assert res.status_code == 201 and password not in res.text
        uid = res.json()['data']['id']
        assert client.post('/admins', json=body).status_code == 409
        assert client.delete(f'/admins/{actor}').status_code == 403
        path = f'/admins/{uid}'
        with runtime.begin() as conn:
            for user_id in [uid, actor]:
                conn.execute(text("""INSERT INTO admin_session(token_hash,admin_id,csrf_hash,expires_at)
                    VALUES (:token,:id,repeat('0',64),now()+interval '8 hours')"""),
                    {'id': user_id, 'token': f'{user_id:064x}'})
            conn.execute(text('UPDATE admin_user SET must_change_password=false WHERE id=:id'), {'id': actor})

        for statement in ("UPDATE audit_log SET reason='changed' WHERE false",
                          'DELETE FROM audit_log WHERE false', 'TRUNCATE audit_log'):
            with pytest.raises(ProgrammingError) as denied_sql, runtime.begin() as conn:
                conn.execute(text(statement))
            assert denied_sql.value.orig.sqlstate == '42501'

        assert client.post(path+'/reset-password', json={'password': password}).status_code == 200
        with Session(owner) as db, db.begin():
            assert db.scalars(text('SELECT admin_id FROM admin_session')).all() == [actor]
        recover = [f.result() for f in concurrent_ops(owner, 'recover', password+'!')]
        with Session(owner) as db:
            ids = db.scalars(text("SELECT request_id FROM audit_log WHERE action='ops.recover' AND target_id=:id ORDER BY id"), {'id': actor}).all()
            assert len(ids) == 2 and set(ids) == set(recover)
            user = db.execute(text("SELECT id, password_hash, must_change_password FROM admin_user WHERE role='SUPER'")).one()
            assert user.id == actor and user.must_change_password
            assert hasher.verify(user.password_hash, password+'!'+str(recover.index(ids[-1])))
            assert db.scalar(text('SELECT count(*) FROM admin_session')) == 0

        assert client.patch(path, json={'enabled': False}).json()['data']['enabled'] is False
        assert client.delete(path).json()['data']['deleted_at']
        assert client.delete(path).status_code == 404
        assert client.get('/admins').json()['data']['total'] == 1
        audit = client.get('/audit').json()['data']
        assert audit['total'] == 7 and audit['items'][0]['action'] == 'admin.delete'
        assert password not in str(audit)

        # Force a real audit failure without changing grants: nonexistent actor violates the FK.
        denied = FastAPI(exception_handlers={SQLAlchemyError: database_error})
        denied.state.engine, denied.state.head = runtime, release_head()
        denied.middleware('http')(trace)
        denied.include_router(build_router(lambda: actor, lambda: -1))
        with TestClient(denied) as test_client:
            assert test_client.post('/admins', json=dict(body, username='rollback')).status_code == 503
        assert client.get('/admins').json()['data']['total'] == 1
        check_member_contract(owner, runtime, actor, client, build_member_router)
        check_event_contract(owner, runtime, actor, build_event_router)
        check_lottery_contract(owner, runtime, actor, build_event_router, build_lottery_router)
        check_import_contract(owner, runtime, actor, build_import_router)


def check_member_contract(owner, runtime, actor, client, build_member_router):
    from app.members import normalize_phone
    from app.main import database_error
    from sqlalchemy.exc import SQLAlchemyError

    demo = FastAPI(exception_handlers={SQLAlchemyError: database_error})
    demo.state.engine, demo.state.head = runtime, release_head()
    demo.middleware('http')(trace)
    demo.include_router(build_member_router(lambda: actor, lambda: actor))

    with TestClient(demo) as member_client:
        overview = member_client.get('/member-center/overview').json()['data']
        assert overview == {
            'members_total': 0,
            'enabled_members': 0,
            'branches_total': 0,
            'disabled_types': 0
        }

        types = member_client.get('/member-types').json()['data']
        assert [item['label'] for item in types['items']] == ['校友', '秘书长', '理事', '会长']

        alpha = member_client.post('/branches', json={
            'name': '光电分会', 'contact': '张老师', 'remark': '主联络窗口', 'enabled': True
        })
        assert alpha.status_code == 201
        alpha_id = alpha.json()['data']['id']

        beta = member_client.post('/branches', json={
            'name': '机械分会', 'contact': '李老师', 'remark': '联合活动', 'enabled': True
        })
        beta_id = beta.json()['data']['id']

        custom_type = member_client.post('/member-types', json={'label': '顾问', 'sort_no': 50, 'enabled': True})
        assert custom_type.status_code == 201
        type_id = custom_type.json()['data']['id']

        payload = {
            'name': '李华',
            'phone': '１３8-0000-1234',
            'gender': 'MALE',
            'employer': '华中科技大学',
            'major': '光学工程',
            'graduation_year': 2012,
            'type_id': type_id,
            'branch_ids': [alpha_id, beta_id],
            'enabled': True
        }
        created = member_client.post('/members', json=payload)
        assert created.status_code == 201
        member = created.json()['data']
        member_id = member['id']
        assert member['phone_norm'] == '+8613800001234'
        assert [branch['name'] for branch in member['branches']] == ['光电分会', '机械分会']
        assert normalize_phone('0086 13800001234') == '+8613800001234'

        members = member_client.get('/members').json()['data']
        assert members['total'] == 1
        assert member_client.get(f'/members?branch_id={alpha_id}').json()['data']['total'] == 1
        assert member_client.get(f'/members?phone=0086-13800001234').json()['data']['total'] == 1

        member_client.patch(f'/branches/{beta_id}', json={
            'name': '机械分会', 'contact': '李老师', 'remark': '联合活动', 'enabled': False
        })
        denied = member_client.post('/members', json={**payload, 'name': '王芳', 'phone': '13900001234', 'branch_ids': [beta_id]})
        assert denied.status_code == 409

        edited = member_client.patch(f'/members/{member_id}', json={
            **payload,
            'phone': '+86 13800009999',
            'branch_ids': [alpha_id, beta_id],
            'enabled': False,
            'version': member['version']
        })
        assert edited.status_code == 200
        changed = edited.json()['data']
        assert changed['version'] == member['version'] + 1
        assert member_client.patch(f'/members/{member_id}', json={
            **payload, 'version': member['version']
        }).status_code == 409

        removed = member_client.delete(f'/members/{member_id}')
        assert removed.status_code == 200 and removed.json()['data']['deleted_at']
        assert member_client.get('/members').json()['data']['total'] == 0
        assert member_client.get('/members?status=deleted').json()['data']['total'] == 1
        assert member_client.post('/members', json={**payload, 'phone': '+8613800009999'}).status_code == 409

        restored = member_client.post(f'/members/{member_id}/restore')
        assert restored.status_code == 200 and restored.json()['data']['deleted_at'] is None

        overview = member_client.get('/member-center/overview').json()['data']
        assert overview['members_total'] == 1
        assert overview['enabled_members'] == 1
        assert overview['branches_total'] == 2

        assert member_client.get('/members').status_code == 200


def check_event_contract(owner, runtime, actor, build_event_router):
    from app.main import database_error
    from sqlalchemy.exc import SQLAlchemyError

    demo = FastAPI(exception_handlers={SQLAlchemyError: database_error})
    demo.state.engine, demo.state.head = runtime, release_head()
    demo.middleware('http')(trace)
    demo.include_router(build_event_router(lambda: actor, lambda: actor))

    with Session(owner) as db, db.begin():
        alpha_id = db.scalar(text("""INSERT INTO branch(name, contact, remark, enabled)
            VALUES ('软件分会', '赵老师', '步骤04联调', true) RETURNING id"""))
        beta_id = db.scalar(text("""INSERT INTO branch(name, contact, remark, enabled)
            VALUES ('材料分会', '钱老师', '步骤04联调', true) RETURNING id"""))
        type_id = db.scalar(text("""SELECT id FROM dict_item
            WHERE dict_code='MEMBER_TYPE' AND label='理事'"""))
        member_id = db.scalar(text("""INSERT INTO member
            (name, phone_norm, gender, major, graduation_year, type_id, enabled)
            VALUES ('王敏', '+8613700001234', 'FEMALE', '材料科学', 2011, :type_id, true)
            RETURNING id"""), {'type_id': type_id})
        db.execute(text("""INSERT INTO member_branch(member_id, branch_id)
            VALUES (:member_id, :branch_id)"""), [
                {'member_id': member_id, 'branch_id': alpha_id},
                {'member_id': member_id, 'branch_id': beta_id}
            ])

    with TestClient(demo) as event_client:
        counts = event_client.get('/event-center/overview').json()['data']
        assert counts == {
            'drafts_total': 0,
            'published_total': 0,
            'live_total': 0,
            'ended_total': 0
        }

        draft_payload = {
            'name': '2027 新年校友沙龙',
            'venue': '光电信息学院报告厅',
            'description': '步骤04契约测试',
            'timezone': 'Asia/Shanghai',
            'start_at': '2027-01-10T14:00:00+08:00',
            'end_at': '2027-01-10T17:00:00+08:00',
            'checkin_start': '2027-01-10T13:30:00+08:00',
            'checkin_end': '2027-01-10T16:30:00+08:00',
            'allow_walk_in': True
        }
        created = event_client.post('/events', json=draft_payload)
        assert created.status_code == 201
        event = created.json()['data']
        event_id = event['id']
        assert event['status'] == 'DRAFT' and event['effective_status'] == 'DRAFT'
        assert event_client.post(f'/events/{event_id}/registrations', json={
            'name': '王敏', 'phone': '13700001234', 'major': '材料科学', 'graduation_year': 2011, 'entry_method': 'SELECT'
        }).status_code == 409

        counts = event_client.get('/event-center/overview').json()['data']
        assert counts['drafts_total'] == 1
        published = event_client.post(f'/events/{event_id}/publish', json={'reason': 'publish'})
        assert published.status_code == 200
        assert published.json()['data']['effective_status'] == 'PUBLISHED'

        registration = event_client.post(f'/events/{event_id}/registrations', json={
            'name': '王敏', 'phone': '13700001234', 'major': '材料科学', 'graduation_year': 2011, 'entry_method': 'SELECT'
        })
        assert registration.status_code == 201
        registration_id = registration.json()['data']['id']
        assert registration.json()['data']['current_match']['matched'] is True
        assert event_client.post(f'/events/{event_id}/registrations', json={
            'name': '王敏', 'phone': '+8613700001234', 'major': '材料科学', 'graduation_year': 2011, 'entry_method': 'MANUAL'
        }).status_code == 409

        walk_in = event_client.post(f'/events/{event_id}/registrations', json={
            'name': '现场补录', 'phone': '13900001234', 'major': '能源工程', 'graduation_year': 2013, 'entry_method': 'WALK_IN'
        })
        assert walk_in.status_code == 201
        walk_in_id = walk_in.json()['data']['id']

        listing = event_client.get(f'/events/{event_id}/registrations?match=matched&status=active').json()['data']
        assert listing['total'] == 1
        match = listing['items'][0]['current_match']
        assert match['member_name'] == '王敏'
        assert [branch['name'] for branch in match['branches']] == ['材料分会', '软件分会']

        removed = event_client.request('DELETE', f'/events/{event_id}/registrations/{registration_id}', json={'reason': 'remove'})
        assert removed.status_code == 200 and removed.json()['data']['deleted_at']
        assert event_client.post(f'/events/{event_id}/registrations', json={
            'name': '王敏', 'phone': '13700001234', 'major': '材料科学', 'graduation_year': 2011, 'entry_method': 'MANUAL'
        }).status_code == 409
        restored = event_client.post(f'/events/{event_id}/registrations/{registration_id}/restore', json={'reason': 'restore'})
        assert restored.status_code == 200 and restored.json()['data']['deleted_at'] is None

        with Session(owner) as db, db.begin():
            db.execute(text("""INSERT INTO event_checkin
                (event_id, registration_id, name, phone_norm, major, graduation_year)
                VALUES (:event_id, :registration_id, '现场补录', '+8613900001234', '能源工程', 2013)"""),
                {'event_id': event_id, 'registration_id': walk_in_id})
        assert event_client.request('DELETE', f'/events/{event_id}/registrations/{walk_in_id}', json={'reason': 'remove'}).status_code == 409

        with Session(owner) as db, db.begin():
            db.execute(text("""UPDATE event_checkin
                SET revoked_at=now(), revoke_reason='revoke'
                WHERE event_id=:event_id AND registration_id=:registration_id"""),
                {'event_id': event_id, 'registration_id': walk_in_id})
            db.execute(text("""INSERT INTO event_checkin
                (event_id, registration_id, name, phone_norm, major, graduation_year)
                VALUES (:event_id, :registration_id, '王敏', '+8613700001234', '材料科学', 2011)"""),
                {'event_id': event_id, 'registration_id': registration_id})
            db.execute(text("""INSERT INTO event_tool(event_id, tool_type, name, enabled)
                VALUES (:event_id, 'LOTTERY', '抽奖工具', true)"""), {'event_id': event_id})
        assert event_client.patch(f'/events/{event_id}/registrations/{walk_in_id}', json={
            'name': '现场补录', 'phone': '13800009999', 'major': '能源工程', 'graduation_year': 2013, 'reason': 'edit'
        }).status_code == 409

        with Session(owner) as db, db.begin():
            db.execute(text("""UPDATE member SET phone_norm='+8613700009999', updated_at=now()
                WHERE phone_norm='+8613700001234'"""))
        unmatched = event_client.get(f'/events/{event_id}/registrations?match=unmatched&status=active').json()['data']
        assert unmatched['total'] == 2
        assert any(item['phone_norm'] == '+8613700001234' for item in unmatched['items'])

        detail = event_client.get(f'/events/{event_id}').json()['data']
        assert detail['registration_total'] == 2
        assert detail['walk_in_total'] == 1
        assert detail['valid_checkins'] == 1
        assert detail['tools_total'] == 1

        checkin_page = event_client.get(f'/events/{event_id}/checkins?status=all').json()['data']
        assert checkin_page['total'] == 2
        assert checkin_page['items'][0]['entry_method'] in ('SELECT', 'WALK_IN')
        assert checkin_page['items'][0]['receipt_version'] >= 1
        assert event_client.get(f'/events/{event_id}/tools').json()['data']['total'] == 1
        assert event_client.get(f'/events/{event_id}/checkin-tool').json()['data']['has_token'] is False

        with Session(owner) as db, db.begin():
            live_event_id = db.scalar(text("""INSERT INTO event
                (name, venue, description, timezone, start_at, end_at, checkin_start, checkin_end, status, allow_walk_in)
                VALUES ('2026 现场签到联调', '校友之家', '步骤06契约测试', 'Asia/Shanghai',
                        now()-interval '10 minutes', now()+interval '2 hours',
                        now()-interval '5 minutes', now()+interval '90 minutes',
                        'PUBLISHED', true)
                RETURNING id"""))

        live_registration = event_client.post(f'/events/{live_event_id}/registrations', json={
            'name': '王敏', 'phone': '13700001234', 'major': '材料科学', 'graduation_year': 2011, 'entry_method': 'SELECT'
        })
        assert live_registration.status_code == 201

        rotated = event_client.post(f'/events/{live_event_id}/checkin-tool/rotate')
        assert rotated.status_code == 200
        rotated_data = rotated.json()['data']
        assert rotated_data['has_token'] is True
        assert rotated_data['public_path'].startswith('/s/')
        token = rotated_data['public_path'].removeprefix('/s/')

        public_state = event_client.get(f'/public/checkin/{token}')
        assert public_state.status_code == 200
        assert public_state.headers['cache-control'] == 'no-store'
        assert public_state.json()['data']['can_submit'] is True
        assert public_state.json()['data']['receipt'] is None

        public_submit = event_client.post(f'/public/checkin/{token}', json={
            'name': '王敏', 'phone': '13700001234', 'major': '材料科学', 'graduation_year': 2011
        })
        assert public_submit.status_code == 200
        receipt = public_submit.json()['data']['receipt']
        assert receipt['name_masked'].startswith('王')
        assert '__Host-aems_checkin=' in public_submit.headers['set-cookie']
        cookie = public_submit.headers['set-cookie'].split(';', 1)[0]
        current_receipt = event_client.get(f'/public/checkin/{token}', headers={'Cookie': cookie}).json()['data']['receipt']
        assert current_receipt['checkin_id'] == receipt['checkin_id']

        live_checkin = event_client.get(f'/events/{live_event_id}/checkins?status=active').json()['data']['items'][0]
        assert live_checkin['entry_method'] == 'SELECT'
        assert live_checkin['receipt_version'] == 1

        revoked = event_client.post(f"/events/{live_event_id}/checkins/{live_checkin['id']}/revoke", json={'reason': 'revoke'})
        assert revoked.status_code == 200
        assert revoked.json()['data']['revoked_at'] is not None
        assert revoked.json()['data']['receipt_version'] == 2
        assert event_client.get(f'/public/checkin/{token}', headers={'Cookie': cookie}).json()['data']['receipt'] is None

        resigned = event_client.post(f"/events/{live_event_id}/checkins/{live_checkin['id']}/resign", json={'reason': 'resign'})
        assert resigned.status_code == 200
        assert resigned.json()['data']['revoked_at'] is None
        assert resigned.json()['data']['receipt_version'] == 3

        walk_in_submit = event_client.post(f'/public/checkin/{token}', json={
            'name': '现场补录', 'phone': '13900008888', 'major': '能源工程', 'graduation_year': 2013
        })
        assert walk_in_submit.status_code == 200
        assert event_client.get(f'/events/{live_event_id}/registrations?status=active').json()['data']['total'] == 2
        walk_in_checkins = event_client.get(f'/events/{live_event_id}/checkins?entry=walk_in&status=active').json()['data']
        assert walk_in_checkins['total'] == 1

        old_token = token
        rotated_again = event_client.post(f'/events/{live_event_id}/checkin-tool/rotate')
        assert rotated_again.status_code == 200
        assert rotated_again.json()['data']['token_version'] == rotated_data['token_version'] + 1
        assert event_client.get(f'/public/checkin/{old_token}').status_code == 404

        second = event_client.post('/events', json={
            **draft_payload,
            'name': '2027 春季企业走访',
            'start_at': '2027-02-10T14:00:00+08:00',
            'end_at': '2027-02-10T17:00:00+08:00',
            'checkin_start': '2027-02-10T13:30:00+08:00',
            'checkin_end': '2027-02-10T16:30:00+08:00'
        }).json()['data']
        event_client.post(f"/events/{second['id']}/publish", json={'reason': 'publish'})
        assert event_client.post(f"/events/{second['id']}/registrations", json={
            'name': '王敏', 'phone': '13700001234', 'major': '材料科学', 'graduation_year': 2011, 'entry_method': 'MANUAL'
        }).status_code == 201

        ended = event_client.post('/events', json={
            **draft_payload,
            'name': '2025 历史活动',
            'start_at': '2025-01-10T14:00:00+08:00',
            'end_at': '2025-01-10T17:00:00+08:00',
            'checkin_start': '2025-01-10T13:30:00+08:00',
            'checkin_end': '2025-01-10T16:30:00+08:00'
        }).json()['data']
        event_client.post(f"/events/{ended['id']}/publish", json={'reason': 'publish'})
        assert event_client.post(f"/events/{ended['id']}/registrations", json={
            'name': '过期活动', 'phone': '13812341234', 'major': None, 'graduation_year': None, 'entry_method': 'MANUAL'
        }).status_code == 409
        event_client.post(f'/events/{event_id}/finish', json={'reason': 'finish'})
        assert event_client.post(f'/events/{event_id}/registrations', json={
            'name': '结束后写入', 'phone': '13812341235', 'major': None, 'graduation_year': None, 'entry_method': 'MANUAL'
        }).status_code == 409


def check_lottery_contract(owner, runtime, actor, build_event_router, build_lottery_router):
    from app.main import database_error
    from sqlalchemy.exc import SQLAlchemyError

    demo = FastAPI(exception_handlers={SQLAlchemyError: database_error})
    demo.state.engine, demo.state.head = runtime, release_head()
    demo.middleware('http')(trace)
    demo.include_router(build_event_router(lambda: actor, lambda: actor))
    demo.include_router(build_lottery_router(lambda: actor, lambda: actor, lambda: actor))

    denied = FastAPI(exception_handlers={SQLAlchemyError: database_error})
    denied.state.engine, denied.state.head = runtime, release_head()
    denied.middleware('http')(trace)
    denied.include_router(build_lottery_router(
        lambda: actor,
        lambda: actor,
        lambda: (_ for _ in ()).throw(HTTPException(403))
    ))

    with Session(owner) as db, db.begin():
        event_id = db.scalar(text("""INSERT INTO event
            (name, venue, description, timezone, start_at, end_at, checkin_start, checkin_end, status, allow_walk_in)
            VALUES ('2026 抽奖联调', '校友之家二层', '步骤07契约测试', 'Asia/Shanghai',
                    now()-interval '20 minutes', now()+interval '2 hours',
                    now()-interval '15 minutes', now()+interval '1 hour',
                    'PUBLISHED', true)
            RETURNING id"""))
        registrations = []
        for payload in (
            ('王敏', '+8613700001234', '材料科学', 2011, 'SELECT'),
            ('现场补录', '+8613900008888', '能源工程', 2013, 'WALK_IN')
        ):
            registration_id = db.scalar(text("""INSERT INTO event_registration
                (event_id, name, phone_norm, major, graduation_year, entry_method)
                VALUES (:event_id, :name, :phone_norm, :major, :graduation_year, :entry_method)
                RETURNING id"""), {
                    'event_id': event_id,
                    'name': payload[0],
                    'phone_norm': payload[1],
                    'major': payload[2],
                    'graduation_year': payload[3],
                    'entry_method': payload[4]
                })
            registrations.append(registration_id)
        for registration_id in registrations:
            db.execute(text("""INSERT INTO event_checkin
                (event_id, registration_id, name, phone_norm, major, graduation_year)
                SELECT event_id, id, name, phone_norm, major, graduation_year
                FROM event_registration
                WHERE id=:registration_id"""), {'registration_id': registration_id})

    png_b64 = 'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAusB9VE3d2QAAAAASUVORK5CYII='

    with TestClient(demo) as client, TestClient(denied) as denied_client:
        assert client.get(f'/events/{event_id}/lottery-tools').json()['data'] == []

        tool1 = client.post(f'/events/{event_id}/lottery-tools', json={'name': '主会场抽奖', 'enabled': True})
        assert tool1.status_code == 201
        tool1_id = tool1.json()['data']['id']
        tool2 = client.post(f'/events/{event_id}/lottery-tools', json={'name': '分会场抽奖', 'enabled': True})
        assert tool2.status_code == 201
        tool2_id = tool2.json()['data']['id']

        uploaded = client.post(f'/tools/{tool1_id}/background', json={
            'file_name': 'lottery-bg.png',
            'content_b64': png_b64
        })
        assert uploaded.status_code == 200
        assert uploaded.json()['data']['has_background'] is True
        background = client.get(f'/tools/{tool1_id}/background')
        assert background.status_code == 200
        assert background.headers['content-type'] == 'image/png'

        prize1 = client.post(f'/tools/{tool1_id}/prizes', json={
            'name': '一等奖',
            'description': '校友纪念礼盒',
            'quota': 1,
            'sort_no': 10
        })
        assert prize1.status_code == 201
        prize1_id = prize1.json()['data']['id']
        assert client.patch(f'/tools/{tool1_id}/prizes/{prize1_id}', json={
            'name': '一等奖',
            'description': '校友纪念礼盒升级版',
            'quota': 1,
            'sort_no': 10
        }).status_code == 200

        prize2 = client.post(f'/tools/{tool2_id}/prizes', json={
            'name': '二等奖',
            'description': '校友文创礼品',
            'quota': 1,
            'sort_no': 20
        })
        assert prize2.status_code == 201
        prize2_id = prize2.json()['data']['id']

        listed = client.get(f'/tools/{tool1_id}/prizes').json()['data']
        assert listed[0]['candidate_count'] == 2

        first_draw = client.post(f'/tools/{tool1_id}/draw', json={
            'prize_id': prize1_id,
            'count': 1,
            'request_key': 'draw-step07-a'
        })
        assert first_draw.status_code == 200
        draw_data = first_draw.json()['data']
        assert draw_data['draw_count'] == 1
        assert draw_data['candidate_count'] == 2
        assert len(draw_data['winners']) == 1
        winner_id = draw_data['winners'][0]['id']
        winner_checkin_id = draw_data['winners'][0]['checkin_id']

        replay = client.post(f'/tools/{tool1_id}/draw', json={
            'prize_id': prize1_id,
            'count': 1,
            'request_key': 'draw-step07-a'
        })
        assert replay.status_code == 200
        assert replay.json()['data']['id'] == draw_data['id']
        assert client.post(f'/tools/{tool1_id}/draw', json={
            'prize_id': prize1_id,
            'count': 2,
            'request_key': 'draw-step07-a'
        }).status_code == 409

        second_draw = client.post(f'/tools/{tool2_id}/draw', json={
            'prize_id': prize2_id,
            'count': 1,
            'request_key': 'draw-step07-b'
        })
        assert second_draw.status_code == 200
        assert second_draw.json()['data']['candidate_count'] == 1
        assert client.post(f'/tools/{tool2_id}/draw', json={
            'prize_id': prize2_id,
            'count': 1,
            'request_key': 'draw-step07-c'
        }).status_code == 409
        assert client.patch(f'/tools/{tool1_id}/prizes/{prize1_id}', json={
            'name': '一等奖',
            'description': '首抽后不应修改',
            'quota': 1,
            'sort_no': 10
        }).status_code == 409

        assert client.post(f'/events/{event_id}/checkins/{winner_checkin_id}/revoke', json={'reason': 'blocked'}).status_code == 409
        assert denied_client.post(f'/tools/{tool1_id}/winners/{winner_id}/revoke', json={'reason': 'denied'}).status_code == 403

        revoked = client.post(f'/tools/{tool1_id}/winners/{winner_id}/revoke', json={'reason': 'super revoke'})
        assert revoked.status_code == 200
        assert revoked.json()['data']['winners'][0]['revoked_at'] is not None

        replay_after_revoke = client.post(f'/tools/{tool1_id}/draw', json={
            'prize_id': prize1_id,
            'count': 1,
            'request_key': 'draw-step07-a'
        })
        assert replay_after_revoke.status_code == 200
        assert replay_after_revoke.json()['data']['winners'][0]['revoked_at'] is not None

        assert client.post(f'/events/{event_id}/checkins/{winner_checkin_id}/revoke', json={'reason': 'after-revoke'}).status_code == 200
        results = client.get(f'/tools/{tool1_id}/results').json()['data']
        assert results['tool']['active_winners'] == 0
        assert results['prizes'][0]['remaining_count'] == 1

        screen = client.get(f'/tools/{tool1_id}/screen')
        assert screen.status_code == 200
        screen_draw = screen.json()['data']['draws'][0]
        assert '*' in screen_draw['winners'][0]['name_masked']
        assert '*' in screen_draw['winners'][0]['phone_masked']
        assert 'phone_norm' not in str(screen_draw)


def check_import_contract(owner, runtime, actor, build_import_router):
    from app.main import database_error
    from sqlalchemy.exc import SQLAlchemyError

    demo = FastAPI(exception_handlers={SQLAlchemyError: database_error})
    demo.state.engine, demo.state.head = runtime, release_head()
    demo.middleware('http')(trace)
    demo.include_router(build_import_router(lambda: actor, lambda: actor))

    def preview_body(import_type, file_name, raw, event_id=None):
        body = {
            'import_type': import_type,
            'file_name': file_name,
            'content_b64': base64.b64encode(raw).decode('ascii')
        }
        if event_id is not None:
            body['event_id'] = event_id
        return body

    with Session(owner) as db, db.begin():
        branch_id = db.scalar(text("""INSERT INTO branch(name, contact, remark, enabled)
            VALUES ('导入测试分会-步骤05', '导入老师', '步骤05', true) RETURNING id"""))
        event_id = db.scalar(text("""INSERT INTO event
            (name, venue, description, timezone, start_at, end_at, checkin_start, checkin_end, status, allow_walk_in)
            VALUES ('2027 导入测试活动', '校友会会议室', '步骤05', 'Asia/Shanghai',
                    '2027-03-10T14:00:00+08:00', '2027-03-10T17:00:00+08:00',
                    '2027-03-10T13:30:00+08:00', '2027-03-10T16:30:00+08:00',
                    'PUBLISHED', true)
            RETURNING id"""))

    with TestClient(demo) as import_client:
        overview = import_client.get('/import-center/overview').json()['data']
        assert overview == {
            'total_batches': 0,
            'pending_batches': 0,
            'completed_batches': 0,
            'expired_batches': 0
        }

        member_file = xlsx_bytes(
            ['姓名', '手机号', '性别', '单位', '华科就读专业', '毕业年份', '所属分会', '会员类型'],
            [
                ['李华', '13800001234', '', '华科', '光学工程', '2012', '导入测试分会-步骤05', '理事'],
                ['李华', '13800001234', '男', '华科', '光学工程', '2012', '导入测试分会-步骤05', '理事'],
                ['王敏', '13700001234', '女', '华科', '材料科学', '2011', '未知分会', '理事'],
                ['周涛', '13600001234', '男', '华科', '计算机', '2010', '导入测试分会-步骤05', '理事']
            ]
        )
        preview = import_client.post('/import-preview', json=preview_body('MEMBER', 'members.xlsx', member_file))
        assert preview.status_code == 201
        batch = preview.json()['data']
        batch_id = batch['id']
        assert batch['valid_rows'] == 2
        assert batch['duplicate_rows'] == 0
        assert batch['error_rows'] == 2
        assert batch['is_owner'] is True
        assert len(batch['error_items']) == 2
        assert import_client.get('/import-batches').json()['data']['total'] == 1

        confirm_key = '1' * 32
        confirmed = import_client.post(f'/import-batches/{batch_id}/confirm', json={'confirm_key': confirm_key})
        assert confirmed.status_code == 200
        result = confirmed.json()['data']
        assert result['status'] == 'COMPLETED'
        assert result['result_created'] == 2
        assert result['result_skipped'] == 0
        assert result['result_errors'] == 2
        replay = import_client.post(f'/import-batches/{batch_id}/confirm', json={'confirm_key': confirm_key})
        assert replay.status_code == 200
        assert replay.json()['data']['result_created'] == 2
        assert import_client.post(f'/import-batches/{batch_id}/confirm', json={'confirm_key': '2' * 32}).status_code == 409
        with Session(owner) as db:
            assert db.scalar(text("""SELECT count(*) FROM member
                WHERE phone_norm IN ('+8613800001234', '+8613600001234')""")) == 2
            assert db.scalar(text("""SELECT count(*) FROM member_branch
                WHERE branch_id=:branch_id"""), {'branch_id': branch_id}) == 2
            actions = db.scalars(text("""SELECT action FROM audit_log
                WHERE target_type='import_batch' ORDER BY id DESC LIMIT 2""")).all()
            assert actions == ['import.confirm', 'import.preview']

        with Session(owner) as db, db.begin():
            db.execute(text("""INSERT INTO member(name, phone_norm, gender, enabled)
                VALUES ('先存在的会员', '+8613900001234', 'MALE', true)"""))

        registration_file = xlsx_bytes(
            ['姓名', '手机号', '华科就读专业', '毕业年份'],
            [
                ['王敏', '13900001234', '材料科学', '2011'],
                ['周涛', '13800009999', '计算机', '2010']
            ]
        )
        preview = import_client.post('/import-preview', json=preview_body(
            'REGISTRATION', 'registrations.xlsx', registration_file, event_id=event_id))
        assert preview.status_code == 201
        registration_batch_id = preview.json()['data']['id']
        registration_confirm = import_client.post(f'/import-batches/{registration_batch_id}/confirm', json={'confirm_key': '3' * 32})
        assert registration_confirm.status_code == 200
        registration_result = registration_confirm.json()['data']
        assert registration_result['result_created'] == 2
        assert registration_result['result_skipped'] == 0
        with Session(owner) as db:
            assert db.scalar(text("""SELECT count(*) FROM event_registration
                WHERE event_id=:event_id AND phone_norm IN ('+8613900001234', '+8613800009999')"""),
                {'event_id': event_id}) == 2

        again = import_client.post('/import-preview', json=preview_body(
            'REGISTRATION', 'registrations.xlsx', registration_file, event_id=event_id))
        assert again.status_code == 201
        duplicate_batch_id = again.json()['data']['id']
        duplicate_confirm = import_client.post(f'/import-batches/{duplicate_batch_id}/confirm', json={'confirm_key': '4' * 32})
        assert duplicate_confirm.status_code == 200
        assert duplicate_confirm.json()['data']['result_created'] == 0
        assert duplicate_confirm.json()['data']['result_skipped'] == 2
        assert import_client.post(f'/import-batches/{duplicate_batch_id}/confirm', json={'confirm_key': '3' * 32}).status_code == 409

        report = import_client.get(f'/import-batches/{batch_id}/errors')
        assert report.status_code == 200
        assert 'text/csv' in report.headers['content-type']
        assert 'row_no' in report.text

        stale = import_client.post('/import-preview', json=preview_body(
            'REGISTRATION', 'registrations.xlsx', registration_file, event_id=event_id))
        assert stale.status_code == 201
        stale_batch_id = stale.json()['data']['id']
        with Session(owner) as db, db.begin():
            db.execute(text("""UPDATE import_batch
                SET expires_at=now()-interval '1 minute'
                WHERE id=:id"""), {'id': stale_batch_id})
        assert import_client.get(f'/import-batches/{stale_batch_id}').json()['data']['status'] == 'EXPIRED'
        assert import_client.post(f'/import-batches/{stale_batch_id}/confirm', json={'confirm_key': '5' * 32}).status_code == 409


@pytest.fixture
def isolated_session(test_urls):
    engine = create_engine(test_urls[0])
    try:
        with engine.connect() as conn:
            outer = conn.begin()
            try:
                with Session(bind=conn, join_transaction_mode='create_savepoint') as session:
                    yield session
            finally:
                outer.rollback()
        assert not inspect(engine).has_table('transaction_probe')
    finally:
        engine.dispose()


def test_service_commit_is_isolated(isolated_session):
    isolated_session.execute(text('CREATE TABLE transaction_probe(id INTEGER)'))
    isolated_session.commit()
    assert isolated_session.scalar(text('SELECT count(*) FROM transaction_probe')) == 0
