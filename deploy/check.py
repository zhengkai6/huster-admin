"""Run from any directory: python3 deploy/check.py (Docker Compose v2)."""
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import sys
import time
from urllib.error import HTTPError, URLError
from urllib.request import ProxyHandler, build_opener

ROOT = Path(__file__).resolve().parents[1]
PROJECT = 'aems-check-' + secrets.token_hex(8)
ENV = {k: v for k, v in os.environ.items() if not k.startswith('COMPOSE_')}
KEYS = ['PG_ADMIN_PASSWORD', 'PG_MIGRATE_PASSWORD', 'PG_APP_PASSWORD']
ENV.update({k: secrets.token_hex(24) for k in KEYS}, WEB_PORT='0')
CMD = ['docker', 'compose', '-p', PROJECT, '--env-file', '/dev/null',
       '-f', str(ROOT / 'compose.yaml')]
http = build_opener(ProxyHandler({}))


def dc(*args):
    p = subprocess.run(CMD + list(args), env=ENV, cwd=ROOT, text=True,
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    if any(ENV[k] in p.stdout for k in KEYS):
        raise RuntimeError('credential detected in Docker output (withheld)')
    if p.returncode:
        raise RuntimeError(p.stdout[-1600:])
    return p.stdout.strip()


def sql(query):
    return dc('exec', '-T', 'db', 'psql', '-XAt', '-v', 'ON_ERROR_STOP=1',
              '-U', 'postgres', '-d', 'aems', '-c', query)


def require(ok, message):
    if not ok:
        raise RuntimeError(message)


def expect(path, status, mime, *, data=None, error=None):
    url = 'http://' + dc('port', 'web', '80') + path
    end = time.monotonic() + 60
    last = None
    while time.monotonic() < end:
        try:
            try:
                response = http.open(url, timeout=6)
            except HTTPError as http_error:
                response = http_error
            with response as r:
                last = (r.status, r.headers.get_content_type())
                if last == (status, mime):
                    body = r.read()
                    if mime != 'application/json':
                        return body
                    ids = r.headers.get_all('X-Request-ID', [])
                    require(len(ids) == 1 and re.fullmatch(r'(?:[0-9a-f]{16}|[0-9a-f]{32})', ids[0]),
                            f'{path}: missing or invalid X-Request-ID')
                    require(json.loads(body) == {'data': data, 'error': error, 'request_id': ids[0]},
                            f'{path}: unexpected JSON envelope or mismatched request ID')
                    require(r.headers.get_all('Retry-After', []) == (['1'] if status == 503 else []),
                            f'{path}: unexpected Retry-After')
                    return
        except (URLError, TimeoutError, ConnectionError):
            pass
        time.sleep(1)
    raise RuntimeError(f'{path}: expected {status} {mime}, got {last}')


def run():
    dc('config', '-q')
    db_up = ['up', '-d', '--wait', '--wait-timeout', '100', 'db']
    try:
        dc(*db_up)
    except RuntimeError:
        print(dc('logs', '--no-color', '--tail', '12', 'db'), file=sys.stderr)
        raise
    perms = sql("SELECT has_schema_privilege('migrator','public','CREATE'), "
                "has_schema_privilege('app_runtime','public','CREATE'), "
                "has_database_privilege('app_runtime','aems','TEMP')")
    require(perms == 't|f|f', 'unexpected database privileges')
    identity = sql('SELECT system_identifier FROM pg_control_system()')
    dc(*db_up[:-1], '--force-recreate', 'db')
    require(sql('SELECT system_identifier FROM pg_control_system()') == identity,
            'database volume changed')
    print('PG: fresh init, role privileges and persistent volume OK', flush=True)

    dc('up', '-d', '--build', 'web')
    live, ready, status = ['/api/v1/' + p for p in ('health/live', 'health/ready', 'status')]
    mime = 'application/json'
    def healthy():
        expect(ready, 200, mime, data={'status': 'ready'})
        expect(status, 200, mime, data={'status': 'ok'})

    def unavailable():
        expect(live, 200, mime, data={'status': 'live'})
        for path in (ready, status):
            expect(path, 503, mime, error={'code': 'unavailable', 'message': 'Service Unavailable'})

    healthy()
    head = dc('run', '--rm', '--no-deps', 'migrate', 'alembic', 'heads').splitlines()[-1].split()[0]
    revision = 'SELECT version_num FROM public.alembic_version'
    require(sql(revision) == head, 'database is not at head')
    oid = sql("SELECT 'public.alembic_version'::regclass::oid")
    require(sql("SELECT has_table_privilege('app_runtime','alembic_version','SELECT'), "
                "has_table_privilege('app_runtime','alembic_version','UPDATE')") == 't|f',
            'unsafe migration version privileges')
    dc('up', '-d', '--force-recreate', 'db', 'migrate', 'api', 'web')
    healthy()
    require(sql(revision) == head and sql("SELECT 'public.alembic_version'::regclass::oid") == oid,
            'migration version/table changed after recreate')
    print(f'1: db healthy -> migrate {head} -> api ready -> web; same table after recreate')

    dc('stop', 'db')
    unavailable()
    dc(*db_up)
    healthy()
    print('2: DB stopped: live=200 ready=503 status=503; restored: ready/status=200')

    # Change only the version marker in this disposable DB, not its schema.
    require(re.fullmatch(r'[A-Za-z0-9_]+', head), 'unexpected revision identifier')
    marker = 'check_' + secrets.token_hex(8)
    sql(f"UPDATE public.alembic_version SET version_num='{marker}' WHERE version_num='{head}'")
    try:
        require(sql(revision) == marker, 'failed to inject revision mismatch')
        unavailable()
    finally:
        sql(f"UPDATE public.alembic_version SET version_num='{head}' WHERE version_num='{marker}'")
    require(sql(revision) == head, 'failed to restore revision')
    healthy()
    print(f'2: wrong revision: live=200 ready=503 status=503; restored {head}: ready/status=200')

    index = expect('/', 200, 'text/html')
    require(b'<html' in index.lower() and expect('/s/check-example', 200, 'text/html') == index,
            'deep link did not serve the built SPA')
    expect('/api/v1/check-does-not-exist', 404, mime,
           error={'code': 'not_found', 'message': 'Not Found'})
    print('3: /s/check-example = SPA index; unknown API = 404 application/json')


if __name__ == '__main__':
    try:
        try:
            run()
        finally:
            try:
                dc('logs', '--no-color')  # Check for secrets without printing logs.
            finally:
                dc('down', '-v', '--rmi', 'local')
    except RuntimeError as exc:
        sys.exit(str(exc))
