"""Operator-only, direct-DB initialization and recovery; never exposed via HTTP."""
import argparse
import getpass
import re
import sys
from secrets import token_hex

from pydantic import SecretStr
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.accounts import append_audit, hasher, revoke_sessions, valid_password
from app.db import make_engine, release_head


def operate(db, command, username, password, ticket):
    if command not in ('init', 'recover') or not re.fullmatch(r'[a-z0-9_.-]{3,64}', username):
        raise ValueError('Invalid operation or username')
    if not re.fullmatch(r'[A-Za-z0-9_-]{1,64}', ticket):
        raise ValueError('Invalid approval reference')
    valid_password(SecretStr(password))
    if db.scalars(text('SELECT version_num FROM alembic_version')).all() != [release_head()]:
        raise ValueError('Migration head mismatch')
    if not db.scalar(text("SELECT tableowner=current_user FROM pg_tables WHERE schemaname='public' AND tablename='admin_user'")):
        raise ValueError('Use the migration owner')
    db.execute(text('SELECT pg_advisory_xact_lock(20402,1)'))
    row = db.execute(text("SELECT id,username FROM admin_user WHERE role='SUPER' FOR UPDATE")).mappings().one_or_none()
    if command == 'init':
        if row:
            raise ValueError('Already initialized; no changes')
        target = db.scalar(text("""INSERT INTO admin_user(username,password_hash,role)
            VALUES (:name,:hash,'SUPER') RETURNING id"""), dict(name=username, hash=hasher.hash(password)))
    else:
        if not row or row['username'] != username:
            raise ValueError('Original SUPER not found; no changes')
        target = row['id']
        db.execute(text('UPDATE admin_user SET password_hash=:hash,must_change_password=true WHERE id=:id'),
                   dict(hash=hasher.hash(password), id=target))
        revoke_sessions(db, target)
    rid = token_hex(8)
    append_audit(db, actor_id=None, action='ops.' + command, target_type='admin_user', target_id=target,
                 reason=ticket, request_id=rid, detail={'must_change_password': True})
    return rid


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=['init', 'recover'])
    parser.add_argument('username')
    parser.add_argument('--ticket', required=True, help='External approval reference, not free text')
    parser.add_argument('--password-stdin', action='store_true', help='Read one temporary password line')
    args = parser.parse_args()
    if args.password_stdin:
        password = sys.stdin.readline(131).removesuffix('\n').removesuffix('\r')
    elif sys.stdin.isatty():
        password = getpass.getpass('Temporary password: ')
        if password != getpass.getpass('Confirm: '):
            parser.exit(1, 'Passwords differ\n')
    else:
        parser.exit(1, 'TTY or --password-stdin required\n')
    engine = make_engine()
    try:
        with Session(engine) as db, db.begin():
            rid = operate(db, args.command, args.username, password, args.ticket)
    except ValueError as exc:
        parser.exit(1, f'{exc}\n')
    except SQLAlchemyError:
        parser.exit(1, 'Database operation failed; verify role, revision and audit permissions\n')
    finally:
        engine.dispose()
    print(f'OK request_id={rid}')


if __name__ == '__main__':
    main()
