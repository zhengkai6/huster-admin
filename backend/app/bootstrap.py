"""Idempotent database bootstrap data for local/dev deployments."""
from secrets import token_hex

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.accounts import append_audit, hasher, revoke_sessions
from app.db import make_engine, release_head

DEFAULT_SUPER_USERNAME = 'admin'
DEFAULT_SUPER_PASSWORD = '888888888888'
DEFAULT_SUPER_REASON = 'seed_default_admin_0_1_0'


def seed_default_super_admin(db):
    if db.scalars(text('SELECT version_num FROM alembic_version')).all() != [release_head()]:
        raise ValueError('Migration head mismatch')
    if not db.scalar(text("SELECT tableowner=current_user FROM pg_tables WHERE schemaname='public' AND tablename='admin_user'")):
        raise ValueError('Use the migration owner')
    db.execute(text('SELECT pg_advisory_xact_lock(20402,2)'))
    current = db.execute(text("SELECT id FROM admin_user WHERE role='SUPER' FOR UPDATE")).mappings().one_or_none()
    if current:
        return False, current['id']
    encoded = hasher.hash(DEFAULT_SUPER_PASSWORD)
    target = db.scalar(text("""UPDATE admin_user
        SET password_hash=:hash, role='SUPER', enabled=true, must_change_password=true, deleted_at=NULL
        WHERE username=:name RETURNING id"""), dict(name=DEFAULT_SUPER_USERNAME, hash=encoded))
    if target is None:
        target = db.scalar(text("""INSERT INTO admin_user(username,password_hash,role,must_change_password)
            VALUES (:name,:hash,'SUPER',true) RETURNING id"""),
            dict(name=DEFAULT_SUPER_USERNAME, hash=encoded))
    else:
        revoke_sessions(db, target)
    append_audit(db, actor_id=None, action='ops.init', target_type='admin_user', target_id=target,
                 reason=DEFAULT_SUPER_REASON, request_id=token_hex(8),
                 detail={'seeded': True, 'must_change_password': True, 'username': DEFAULT_SUPER_USERNAME})
    return True, target


def main():
    engine = make_engine()
    try:
        with Session(engine) as db, db.begin():
            created, target = seed_default_super_admin(db)
    except ValueError as exc:
        raise SystemExit(f'{exc}\n') from None
    except SQLAlchemyError:
        raise SystemExit('Database bootstrap failed\n') from None
    finally:
        engine.dispose()
    status = 'seeded' if created else 'skipped'
    print(f'{status} admin_id={target}')


if __name__ == '__main__':
    main()
