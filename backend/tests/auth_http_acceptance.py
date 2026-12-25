"""Explicit-only suite: run with sh run-auth-acceptance.sh, never against an existing DB."""
import os
import ssl
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack

import httpx
import pytest
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import Session

from app.ops import operate


ORIGIN = 'https://127.0.0.1:8443'
NAME = '__Host-aems_session'
FIRST = 'Only-for-tests.temp-317'
NEW = 'Only-for-tests.new-624'
RECOVERY = 'Only-for-tests.recover-831'
OWNER = 'postgresql+psycopg://migrator@db/aems_test'
RUNTIME = 'postgresql+psycopg://app_runtime@db/aems_test'


@pytest.fixture(scope='module')
def owner():
    assert os.getenv('AUTH_HTTP_DISPOSABLE') == '1'
    assert (os.getenv('TEST_MIGRATION_URL'), os.getenv('TEST_API_URL')) == (OWNER, RUNTIME)
    engine = create_engine(OWNER)
    try:
        assert not inspect(engine).get_table_names(), 'refusing an existing database'
        subprocess.run(['alembic', 'upgrade', 'head'], check=True, env={**os.environ, 'DATABASE_URL': OWNER})
        with engine.begin() as conn:
            conn.execute(text('GRANT SELECT ON alembic_version TO app_runtime'))
        yield engine
    finally:
        engine.dispose()


@pytest.fixture(scope='module')
def tls(tmp_path_factory):
    tmp = tmp_path_factory.mktemp('tls')
    cert, key = str(tmp / 'cert.pem'), str(tmp / 'key.pem')
    subprocess.run(['openssl', 'req', '-x509', '-newkey', 'rsa:2048', '-nodes', '-days', '1',
                    '-subj', '/CN=127.0.0.1', '-addext', 'subjectAltName=IP:127.0.0.1',
                    '-out', cert, '-keyout', key], check=True, capture_output=True)
    return cert, key


@pytest.fixture
def clients(owner, tls):
    # Each scenario starts at first login, with a new limiter and cookie jars.
    with Session(owner) as db, db.begin():
        command = 'recover' if db.scalar(text("SELECT count(*) FROM admin_user WHERE role='SUPER'")) else 'init'
        operate(db, command, 'root', FIRST, 'HTTP_SETUP')
    cert, key = tls
    with subprocess.Popen(['uvicorn', 'app.main:app', '--host', '127.0.0.1', '--port', '8443',
                           '--ssl-certfile', cert, '--ssl-keyfile', key, '--no-access-log'],
                          env={**os.environ, 'DATABASE_URL': RUNTIME, 'AEMS_ALLOWED_ORIGINS': ORIGIN}) as api:
        try:
            with ExitStack() as stack:
                def create():
                    return stack.enter_context(httpx.Client(base_url=ORIGIN+'/api/v1/', trust_env=False,
                                               verify=ssl.create_default_context(cafile=cert)))
                probe = create()
                for _ in range(100):
                    assert api.poll() is None, 'API exited before startup'
                    try:
                        if probe.get('health/ready').status_code == 200:
                            break
                    except httpx.ConnectError:
                        pass
                    time.sleep(.1)
                else:
                    pytest.fail('API not ready')
                yield create
        finally:
            api.terminate()


def login(c, password=FIRST, username='root', ip='192.0.2.1'):
    return c.post('auth/login', headers={'Origin': ORIGIN, 'X-Real-IP': ip},
                  json={'username': username, 'password': password})


def session(res, role='SUPER', first=True):
    assert res.status_code == 200
    body = res.json()
    assert body['error'] is None and body['request_id'] == res.headers['X-Request-ID']
    user = body['data']['user']
    assert set(user) == {'id', 'username', 'role', 'must_change_password'}
    assert user['role'] == role and user['must_change_password'] is first
    assert res.headers['cache-control'] == 'no-store'
    return {'Origin': ORIGIN, 'X-CSRF-Token': body['data']['csrf_token']}


def change(c, headers, old=FIRST, new=NEW):
    return c.post('auth/change-password', headers=headers, json={'old_password': old, 'new_password': new})


def test_first_change_and_recovery(clients, owner):
    root, other = clients(), clients()
    assert root.get('auth/me').status_code == 401
    res = login(root)
    headers = session(res)
    assert all(flag in res.headers['set-cookie'].lower() for flag in ('secure', 'httponly', 'samesite=strict', 'path=/'))
    original = root.cookies[NAME]
    assert session(root.get('auth/me')) == headers
    session(login(other))
    assert root.get('admins').status_code == 403
    assert root.post('admins', headers=headers, json={'username': 'blocked', 'password': NEW}).status_code == 403
    changed = change(root, headers)
    fresh = session(changed, first=False)
    assert root.cookies[NAME] != original and fresh != headers
    assert other.get('auth/me').status_code == 401
    assert root.get('admins').status_code == 200
    assert login(other).status_code == 401
    with Session(owner) as db, db.begin():
        assert db.scalar(text('SELECT action FROM audit_log WHERE request_id=:rid'),
                         {'rid': changed.headers['X-Request-ID']}) == 'auth.change_password'
        rid = operate(db, 'recover', 'root', RECOVERY, 'HTTP_RECOVERY')
        assert db.scalar(text('SELECT reason FROM audit_log WHERE request_id=:rid'), {'rid': rid}) == 'HTTP_RECOVERY'
    assert root.get('auth/me').status_code == 401
    assert login(other, NEW).status_code == 401
    session(login(other, RECOVERY))
    assert other.get('audit').status_code == 403


def test_authorization_and_write_guards(clients):
    root, helper = clients(), clients()
    body = {'username': 'assistant', 'password': FIRST}
    for headers in ({}, {'Origin': 'https://other.invalid'}):
        assert root.post('auth/login', headers=headers, json={'username': 'root', 'password': FIRST}).status_code == 403
    admin = session(change(root, session(login(root))), first=False)
    for invalid in ({'Origin': ORIGIN}, {'X-CSRF-Token': admin['X-CSRF-Token']},
                    {**admin, 'Origin': 'https://other.invalid'}, {**admin, 'X-CSRF-Token': 'invalid'}):
        assert root.post('admins', headers=invalid, json=body).status_code == 403
    created = root.post('admins', headers=admin, json=body)
    assert created.status_code == 201  # None of the rejected writes reserved the username.
    path = 'admins/' + str(created.json()['data']['id'])
    initial = session(login(helper, username='assistant'), 'ASSISTANT')
    staff = session(change(helper, initial), 'ASSISTANT', False)
    for target in ('admins', 'audit'):
        assert helper.get(target).status_code == 403
    assert helper.patch(path, headers=staff, json={'enabled': False}).status_code == 403
    assert root.post(path+'/reset-password', headers=admin, json={'password': FIRST}).status_code == 200
    assert helper.get('auth/me').status_code == 401
    session(login(helper, username='assistant'), 'ASSISTANT')
    assert root.patch(path, headers=admin, json={'enabled': False}).status_code == 200
    assert helper.get('auth/me').status_code == 401
    assert login(helper, username='assistant').status_code == 401


@pytest.mark.parametrize('expiry', ['idle', 'absolute'])
def test_expiry(clients, owner, expiry):
    c = clients()
    session(login(c))
    with owner.begin() as db:
        db.execute(text("""UPDATE admin_session SET created_at=now()-interval '9 hours',
            last_seen_at=CASE WHEN :idle THEN now()-interval '31 minutes' ELSE now() END,
            expires_at=CASE WHEN :idle THEN now()+interval '1 hour' ELSE now()-interval '1 minute' END
            WHERE admin_id=(SELECT id FROM admin_user WHERE username='root')"""), {'idle': expiry == 'idle'})
    assert c.get('auth/me').status_code == 401


def test_logout(clients):
    c, saved = clients(), clients()
    headers = session(login(c))
    saved.cookies.update(c.cookies)
    assert c.post('auth/logout', headers={'Origin': ORIGIN}).status_code == 403
    assert saved.get('auth/me').status_code == 200
    assert c.post('auth/logout', headers=headers).status_code == 200
    assert NAME not in c.cookies and saved.get('auth/me').status_code == 401


def test_independent_backoff_and_retry(clients):
    c = clients()
    for i in range(5):
        assert login(c, 'wrong', ip=f'192.0.2.{i+1}').status_code == 401
    account = login(c, ip='198.51.100.1')
    assert account.status_code == 429 and int(account.headers['Retry-After']) > 0
    for i in range(20):
        assert login(c, 'wrong', f'absent-{i}', '203.0.113.1').status_code == 401
    ip = login(c, 'wrong', 'another-user', '203.0.113.1')
    assert ip.status_code == 429 and int(ip.headers['Retry-After']) > 0
    assert login(c, 'wrong', 'another-user', '203.0.113.2').status_code == 401
    time.sleep(max(int(r.headers['Retry-After']) for r in (account, ip)) + .1)
    session(login(c, ip='203.0.113.1'))


def test_audit_failure_rolls_back_password_and_revocation(clients, owner):
    root, other = clients(), clients()
    headers = session(login(root))
    session(login(other))
    with owner.begin() as db:
        db.execute(text("ALTER TABLE audit_log ADD CONSTRAINT reject_change_for_test CHECK (action <> 'auth.change_password') NOT VALID"))
    try:
        res = change(root, headers)
        assert res.status_code == 503 and 'set-cookie' not in res.headers
        with owner.connect() as db:
            assert db.scalar(text('SELECT count(*) FROM audit_log WHERE request_id=:rid'), {'rid': res.headers['X-Request-ID']}) == 0
        assert session(root.get('auth/me')) == headers
        session(other.get('auth/me'))
        assert login(other, NEW).status_code == 401
        session(login(other, FIRST))
    finally:
        with owner.begin() as db:
            db.execute(text('ALTER TABLE audit_log DROP CONSTRAINT reject_change_for_test'))


def test_login_waiting_on_recovery_rechecks_password(clients, owner):
    c = clients()
    with ThreadPoolExecutor(max_workers=1) as pool:
        with Session(owner) as db, db.begin():
            operate(db, 'recover', 'root', RECOVERY, 'HTTP_RACE')
            future = pool.submit(login, c)
            for _ in range(50):
                if db.scalar(text('SELECT EXISTS(SELECT FROM pg_stat_activity WHERE pg_backend_pid()=ANY(pg_blocking_pids(pid)))')):
                    break
                time.sleep(.02)
            else:
                pytest.fail('login did not wait on the account lock')
        assert future.result().status_code == 401
    with owner.connect() as db:
        assert db.scalar(text("SELECT count(*) FROM admin_session WHERE admin_id=(SELECT id FROM admin_user WHERE username='root')")) == 0
    session(login(c, RECOVERY))
