"""Expand event_checkin update grants for step 06 resign flow."""
from alembic import op

revision = '0006_checkin_resign_grants'
down_revision = '0005_imports'
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""DO $$ DECLARE r text := CASE WHEN current_user='migrate' THEN 'api' ELSE 'app_runtime' END;
    BEGIN
        EXECUTE format(
            'GRANT UPDATE(name,phone_norm,major,graduation_year,checked_at,revoked_at,revoke_reason,receipt_version,device_digest) ON event_checkin TO %I',
            r
        );
    END $$""")


def downgrade():
    op.execute("""DO $$ DECLARE r text := CASE WHEN current_user='migrate' THEN 'api' ELSE 'app_runtime' END;
    BEGIN
        EXECUTE format(
            'REVOKE UPDATE(name,phone_norm,major,graduation_year,checked_at,revoked_at,revoke_reason,receipt_version,device_digest) ON event_checkin FROM %I',
            r
        );
        EXECUTE format(
            'GRANT UPDATE(revoked_at,revoke_reason,receipt_version,device_digest) ON event_checkin TO %I',
            r
        );
    END $$""")
