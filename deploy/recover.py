"""AEMS 0.1.0 step 08 - backup set creation and isolated restore rehearsal.

    python3 deploy/recover.py backup  [--set DIR] [--timeout SEC]
    python3 deploy/recover.py restore --set DIR [--keep]

`backup` drains in-flight writes, applies the read-only backup role, dumps the
running database with `pg_dump -Fc` and writes a manifest with the Alembic
revision, the image identifiers, the business counts, the per-event and
per-prize ledger and the digest of every referenced upload. `restore` replays
that set on a fresh volume in an isolated project, checks the manifest and the
dump checksum, compares the ledger, recomputes the stored digests and then
proves the counter-examples: a copy whose referenced background is missing, or
whose stored bytes no longer match the recorded checksum, must be rejected even
though the rest of the database is intact.

Off-host encrypted retention, immutability, the RPO/RTO targets and the
approval trail stay with operations; this script only produces and rehearses a
set. Nothing outside `deploy/backups` is written, and the source stack keeps
running.
"""
import argparse
import hashlib
import json
import os
import secrets
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
COMPOSE_FILE = ROOT / 'compose.yaml'
BACKUP_DIR = ROOT / 'deploy' / 'backups'
DB_NAME = 'aems'
SEP = '\x1f'
MANIFEST_VERSION = 1

COUNTS_SQL = """
SELECT 'event', count(*) FROM event
UNION ALL SELECT 'event_registration', count(*) FROM event_registration WHERE deleted_at IS NULL
UNION ALL SELECT 'event_checkin', count(*) FROM event_checkin WHERE revoked_at IS NULL
UNION ALL SELECT 'event_tool', count(*) FROM event_tool
UNION ALL SELECT 'lottery_prize', count(*) FROM lottery_prize
UNION ALL SELECT 'lottery_draw', count(*) FROM lottery_draw
UNION ALL SELECT 'lottery_winner_active', count(*) FROM lottery_winner WHERE revoked_at IS NULL
UNION ALL SELECT 'lottery_background', count(*) FROM lottery_background
ORDER BY 1
"""

EVENTS_SQL = """
SELECT e.id, e.name, e.status,
 (SELECT count(*) FROM event_registration r WHERE r.event_id=e.id AND r.deleted_at IS NULL),
 (SELECT count(*) FROM event_checkin c WHERE c.event_id=e.id AND c.revoked_at IS NULL),
 (SELECT count(*) FROM lottery_draw d WHERE d.event_id=e.id),
 (SELECT count(*) FROM lottery_winner w WHERE w.event_id=e.id AND w.revoked_at IS NULL)
FROM event e ORDER BY e.id
"""

PRIZES_SQL = """
SELECT p.id, p.event_id, p.tool_id, p.quota,
 (SELECT count(*) FROM lottery_winner w JOIN lottery_draw d ON d.id=w.draw_id
   WHERE d.prize_id=p.id AND w.revoked_at IS NULL)
FROM lottery_prize p ORDER BY p.id
"""

OBJECTS_SQL = """
SELECT b.asset_key, b.event_id, b.tool_id, b.file_name, b.content_type, b.byte_size, b.sha256,
 (SELECT count(*) FROM event_tool t WHERE t.background_key=b.asset_key)
FROM lottery_background b ORDER BY b.asset_key
"""

# Every row must be zero: cross-event references, dangling or tampered
# attachments and duplicate active winners are all release blockers.
INTEGRITY_SQL = """
SELECT 'draw_tool_event', count(*) FROM lottery_draw d
  JOIN event_tool t ON t.id=d.tool_id WHERE t.event_id<>d.event_id
UNION ALL SELECT 'prize_tool_event', count(*) FROM lottery_prize p
  JOIN event_tool t ON t.id=p.tool_id WHERE t.event_id<>p.event_id
UNION ALL SELECT 'draw_prize_pair', count(*) FROM lottery_draw d
  JOIN lottery_prize p ON p.id=d.prize_id WHERE p.event_id<>d.event_id OR p.tool_id<>d.tool_id
UNION ALL SELECT 'winner_draw_event', count(*) FROM lottery_winner w
  JOIN lottery_draw d ON d.id=w.draw_id WHERE d.event_id<>w.event_id
UNION ALL SELECT 'winner_checkin_event', count(*) FROM lottery_winner w
  JOIN event_checkin c ON c.id=w.checkin_id WHERE c.event_id<>w.event_id
UNION ALL SELECT 'checkin_registration_event', count(*) FROM event_checkin c
  JOIN event_registration r ON r.id=c.registration_id WHERE r.event_id<>c.event_id
UNION ALL SELECT 'background_tool_event', count(*) FROM lottery_background b
  JOIN event_tool t ON t.id=b.tool_id WHERE t.event_id<>b.event_id
UNION ALL SELECT 'dangling_background_ref', count(*) FROM event_tool t
  WHERE t.background_key IS NOT NULL
    AND NOT EXISTS (SELECT 1 FROM lottery_background b WHERE b.asset_key=t.background_key)
UNION ALL SELECT 'background_digest', count(*) FROM lottery_background b
  WHERE b.sha256 <> encode(sha256(b.content),'hex')
UNION ALL SELECT 'prize_over_quota', count(*) FROM (
  SELECT p.quota - (SELECT count(*) FROM lottery_winner w JOIN lottery_draw d ON d.id=w.draw_id
    WHERE d.prize_id=p.id AND w.revoked_at IS NULL) AS remaining FROM lottery_prize p
) x WHERE remaining < 0
UNION ALL SELECT 'active_winner_duplicate', count(*) FROM (
  SELECT event_id, checkin_id FROM lottery_winner WHERE revoked_at IS NULL GROUP BY 1,2 HAVING count(*)>1
) x
UNION ALL SELECT 'winner_ordinal_duplicate', count(*) FROM (
  SELECT draw_id, ordinal FROM lottery_winner GROUP BY 1,2 HAVING count(*)>1
) x
ORDER BY 1
"""


def die(message):
    sys.exit(message)


def clean_env(extra=None):
    env = {k: v for k, v in os.environ.items() if not k.startswith('COMPOSE_')}
    env.update(extra or {})
    return env


class Stack:
    """A Compose invocation bound to one project."""

    def __init__(self, project=None, env=None, files=(COMPOSE_FILE,), env_file=None):
        self.cmd = ['docker', 'compose']
        for path in files:
            self.cmd += ['-f', str(path)]
        if project:
            self.cmd += ['-p', project]
        if env_file:
            self.cmd += ['--env-file', str(env_file)]
        self.env = clean_env(env)

    def run(self, *args, stdin_text=None, stdin_bytes=None, capture=False, binary=False, timeout=1800):
        proc = subprocess.run(
            self.cmd + list(args), cwd=ROOT, env=self.env, timeout=timeout,
            input=stdin_bytes if binary else stdin_text, text=not binary,
            stdout=subprocess.PIPE if (capture or binary) else subprocess.DEVNULL,
            stderr=subprocess.PIPE)
        err = proc.stderr if binary else (proc.stderr or '')
        if proc.returncode:
            text = err.decode('utf-8', 'replace') if binary else err
            raise RuntimeError(f'`{" ".join(self.cmd[2:])} {args[0]}` failed: {text.strip()[-1500:]}')
        self.reject_secrets(proc.stderr)
        return proc.stdout

    def sql(self, query, user='backup_ro', name=DB_NAME):
        return self.run('exec', '-T', 'db', 'psql', '-XAt', '-F', SEP,
                        '-v', 'ON_ERROR_STOP=1', '-U', user, '-d', name,
                        stdin_text=query, capture=True)

    def rows(self, query, **kwargs):
        return [line.split(SEP) for line in self.sql(query, **kwargs).splitlines() if line]

    def pairs(self, query, **kwargs):
        return {row[0]: row[1] for row in self.rows(query, **kwargs)}

    @staticmethod
    def reject_secrets(stream):
        if not stream:
            return
        text = stream.decode('utf-8', 'replace') if isinstance(stream, bytes) else stream
        for key in ('PG_ADMIN_PASSWORD', 'PG_MIGRATE_PASSWORD', 'PG_APP_PASSWORD'):
            value = os.environ.get(key)
            if value and value in text:
                raise RuntimeError('credential detected in Docker output (withheld)')


def drain(stack, timeout):
    """Wait until no other backend holds an open transaction, then dump."""
    deadline = time.monotonic() + timeout
    while True:
        busy = stack.sql(f"""SELECT count(*) FROM pg_stat_activity
            WHERE datname='{DB_NAME}' AND pid<>pg_backend_pid()
              AND (state='active' OR state LIKE 'idle in transaction%')""", user='postgres').strip()
        if busy == '0':
            return
        if time.monotonic() > deadline:
            raise RuntimeError(f'write barrier timeout: {busy} open transaction(s)')
        time.sleep(0.5)


def ensure_backup_role(stack):
    script = (ROOT / 'deploy' / 'postgres' / '20-backup-role.sql').read_text()
    stack.run('exec', '-T', 'db', 'psql', '-X', '-v', 'ON_ERROR_STOP=1',
              '-U', 'postgres', '-d', DB_NAME, stdin_text=script, capture=True)


def digest_file(path):
    sha = hashlib.sha256()
    with open(path, 'rb') as handle:
        for block in iter(lambda: handle.read(1 << 20), b''):
            sha.update(block)
    return sha.hexdigest()


def stack_images(stack):
    records = json.loads(stack.run('images', '--format', 'json', capture=True) or '[]')
    images = {}
    for record in records:
        service = record['ContainerName'].rsplit('-', 1)[0].rsplit('-', 1)[-1]
        if not record.get('Tag'):
            continue
        images[service] = {'ref': f"{record['Repository']}:{record['Tag']}", 'id': record['ID']}
    return images


def repo_head(stack):
    out = stack.run('run', '--rm', '--no-deps', 'migrate', 'alembic', 'heads', capture=True)
    return out.splitlines()[-1].split()[0]


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def backup(args):
    stack = Stack()
    set_dir = Path(args.set).resolve() if args.set else BACKUP_DIR / datetime.now(
        timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    require(not set_dir.exists(), f'{set_dir} already exists')
    set_dir.mkdir(parents=True)

    ensure_backup_role(stack)
    drain(stack, args.timeout)
    consistent_point = stack.sql('SELECT now()', user='postgres').strip()
    revision = stack.sql('SELECT version_num FROM public.alembic_version').strip()

    counts = stack.pairs(COUNTS_SQL)
    events = stack.rows(EVENTS_SQL)
    prizes = stack.rows(PRIZES_SQL)
    objects = stack.rows(OBJECTS_SQL)
    integrity = {key: int(value) for key, value in stack.pairs(INTEGRITY_SQL).items()}
    blocked = {key: value for key, value in integrity.items() if value}
    require(not blocked, f'source data already fails integrity: {blocked}')
    require(int(counts['lottery_background']) > 0
            and any(int(row[7]) > 0 for row in objects),
            'no referenced upload in the source: step 07/08 joint verification needs one')

    dump = set_dir / 'database.dump'
    data = stack.run('exec', '-T', 'db', 'pg_dump', '-U', 'backup_ro', '-d', DB_NAME, '-Fc',
                     binary=True, capture=True)
    dump.write_bytes(data)

    manifest = {
        'manifest_version': MANIFEST_VERSION,
        'created_at': datetime.now(timezone.utc).isoformat(),
        'consistent_point': consistent_point,
        'alembic_revision': revision,
        'images': stack_images(stack),
        'database': {'file': dump.name, 'sha256': digest_file(dump), 'bytes': dump.stat().st_size},
        'counts': counts,
        'events': events,
        'prizes': prizes,
        'objects': objects,
        'integrity': integrity,
    }
    (set_dir / 'manifest.json').write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + '\n')
    print(f'set: {set_dir}')
    print(f"revision={revision} dump={manifest['database']['bytes']}B "
          f"sha256={manifest['database']['sha256'][:16]}...")
    print('counts=' + ', '.join(f'{k}={v}' for k, v in counts.items()))
    print(f'referenced uploads={sum(1 for row in objects if int(row[7]) > 0)} of {len(objects)}')


def verify_ledger(stack, manifest):
    counts = stack.pairs(COUNTS_SQL, user='postgres')
    require(counts == manifest['counts'], f"counts differ: {counts} != {manifest['counts']}")
    require(stack.rows(EVENTS_SQL, user='postgres') == manifest['events'], 'event ledger differs')
    require(stack.rows(PRIZES_SQL, user='postgres') == manifest['prizes'], 'prize ledger differs')
    integrity = {key: int(value) for key, value in stack.pairs(INTEGRITY_SQL, user='postgres').items()}
    blocked = {key: value for key, value in integrity.items() if value}
    require(not blocked, f'restored data fails integrity: {blocked}')
    return len(manifest['events']), len(manifest['prizes'])


def verify_objects(stack, manifest):
    rows = stack.rows("""SELECT asset_key, byte_size, sha256,
        encode(sha256(content),'hex'),
        (SELECT count(*) FROM event_tool t WHERE t.background_key=b.asset_key)
        FROM lottery_background b ORDER BY asset_key""", user='postgres')
    expected = {row[0]: row for row in manifest['objects']}
    require(len(rows) == len(expected), f'object count differs: {len(rows)} != {len(expected)}')
    referenced = 0
    for key, size, recorded, recomputed, refs in rows:
        want = expected.get(key)
        require(want is not None, f'unexpected object {key}')
        require(size == want[5] and recorded == want[6], f'object {key} metadata differs')
        require(recomputed == recorded, f'object {key} bytes do not match the recorded digest')
        referenced += int(refs) > 0
    return referenced


def counter_examples(stack):
    """Both cases must be detected; both run only in the disposable instance."""
    results = []
    target = stack.sql("""SELECT t.background_key FROM event_tool t
        WHERE t.background_key IS NOT NULL ORDER BY t.id LIMIT 1""", user='postgres').strip()
    require(target, 'no referenced upload to build the counter-example from')

    stack.sql(f"""UPDATE lottery_background SET content='\\x00'::bytea WHERE asset_key='{target}'""",
              user='postgres')
    tampered = int(stack.pairs(INTEGRITY_SQL, user='postgres')['background_digest'])
    require(tampered > 0, 'tampered upload bytes were NOT rejected')
    results.append(f'tampered upload bytes rejected (background_digest={tampered})')

    stack.sql(f"DELETE FROM lottery_background WHERE asset_key='{target}'", user='postgres')
    dangling = int(stack.pairs(INTEGRITY_SQL, user='postgres')['dangling_background_ref'])
    require(dangling > 0, 'missing referenced upload was NOT rejected')
    results.append(f'missing referenced upload rejected (dangling_background_ref={dangling})')
    return results


def restore(args):
    set_dir = Path(args.set).resolve()
    manifest = json.loads((set_dir / 'manifest.json').read_text())
    require(manifest.get('manifest_version') == MANIFEST_VERSION, 'unsupported manifest version')
    dump = set_dir / manifest['database']['file']
    require(dump.is_file(), f'missing dump {dump}')
    require(dump.stat().st_size == manifest['database']['bytes'], 'dump size differs from manifest')
    require(digest_file(dump) == manifest['database']['sha256'], 'dump checksum differs from manifest')
    print(f'set {set_dir}: manifest and dump checksum OK ({manifest["database"]["bytes"]}B)')

    source = Stack()
    head = repo_head(source)
    require(manifest['alembic_revision'] == head,
            f"set revision {manifest['alembic_revision']} != release head {head}")

    project = 'aems-restore-' + secrets.token_hex(6)
    overlay = set_dir / 'restore-images.override.yaml'
    overlay.write_text('services:\n' + ''.join(
        f"  {service}: {{image: \"{image['ref']}\"}}\n"
        for service, image in sorted(manifest['images'].items()) if service != 'db'))

    env = {'PG_ADMIN_PASSWORD': secrets.token_hex(24),
           'PG_MIGRATE_PASSWORD': secrets.token_hex(24),
           'PG_APP_PASSWORD': secrets.token_hex(24),
           'WEB_PORT': '0',
           'AEMS_ALLOWED_ORIGINS': 'http://127.0.0.1:8080'}
    stack = Stack(project=project, env=env, files=(COMPOSE_FILE, overlay), env_file='/dev/null')
    print(f'isolated project {project}; reusing {sorted(manifest["images"])} images')

    try:
        stack.run('up', '-d', '--wait', '--wait-timeout', '180', 'db')
        stack.run('exec', '-T', 'db', 'psql', '-X', '-v', 'ON_ERROR_STOP=1', '-U', 'postgres',
                  '-d', DB_NAME, stdin_text=(ROOT / 'deploy' / 'postgres' / '20-backup-role.sql').read_text(),
                  capture=True)
        stack.run('exec', '-T', 'db', 'pg_restore', '--exit-on-error', '-U', 'postgres', '-d', DB_NAME,
                  binary=True, stdin_bytes=dump.read_bytes())
        restored = stack.sql('SELECT version_num FROM public.alembic_version', user='postgres').strip()
        require(restored == head, f'restored revision {restored} != {head}')
        print(f'pg_restore --exit-on-error OK; revision {restored}')

        events, prizes = verify_ledger(stack, manifest)
        referenced = verify_objects(stack, manifest)
        print(f'ledger matches: {events} event(s), {prizes} prize(s), {referenced} referenced upload(s)')

        stack.run('up', '-d', '--wait', '--wait-timeout', '240', 'api', 'web')
        port = stack.run('port', 'web', '80', capture=True).strip().rsplit(':', 1)[-1]
        for path, marker in (('/api/v1/health/ready', b'"status":"ready"'),
                             ('/screen/2', b'<html')):
            body = fetch(f'http://127.0.0.1:{port}{path}')
            require(marker in body, f'{path} did not serve the expected body')
            print(f'  http://127.0.0.1:{port}{path} -> 200 with {marker.decode()}')

        for line in counter_examples(stack):
            print(f'  counter-example: {line}')
        print(f'project {project} verified')
    finally:
        if args.keep:
            print(f'kept {project} on port {stack.run("port", "web", "80", capture=True).strip()}')
        else:
            stack.run('down', '-v', '--remove-orphans')
            print(f'removed {project}')


def fetch(url):
    import urllib.error
    import urllib.request
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(url, timeout=10) as response:
            return response.read()
    except urllib.error.HTTPError as error:
        return error.read()


def main():
    parser = argparse.ArgumentParser(description='AEMS step 08 backup and restore rehearsal')
    commands = parser.add_subparsers(dest='command', required=True)
    make = commands.add_parser('backup', help='write a verifiable backup set')
    make.add_argument('--set', help='target directory (default deploy/backups/<utc stamp>)')
    make.add_argument('--timeout', type=int, default=60, help='write-barrier drain timeout in seconds')
    make.set_defaults(func=backup)
    replay = commands.add_parser('restore', help='replay a set on an isolated fresh volume')
    replay.add_argument('--set', required=True, help='backup set directory')
    replay.add_argument('--keep', action='store_true', help='leave the isolated stack running')
    replay.set_defaults(func=restore)
    args = parser.parse_args()
    try:
        args.func(args)
    except RuntimeError as exc:
        die(str(exc))


if __name__ == '__main__':
    main()
