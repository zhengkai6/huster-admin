"""Accounts, revocable sessions and append-only runtime audit."""
from alembic import op

revision = '0002_accounts'
down_revision = '0001_baseline'
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""CREATE TABLE admin_user (
        id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
        username varchar(64) NOT NULL UNIQUE CHECK (username ~ '^[a-z0-9_.-]{3,64}$'),
        password_hash text NOT NULL,
        role text NOT NULL DEFAULT 'ASSISTANT' CHECK (role IN ('SUPER','ASSISTANT')),
        enabled boolean NOT NULL DEFAULT true,
        must_change_password boolean NOT NULL DEFAULT true,
        deleted_at timestamptz,
        CHECK (deleted_at IS NULL OR NOT enabled),
        CHECK (role <> 'SUPER' OR (enabled AND deleted_at IS NULL))
    )""")
    op.execute("CREATE UNIQUE INDEX admin_one_super ON admin_user(role) WHERE role='SUPER'")
    op.execute("""CREATE TABLE admin_session (
        token_hash varchar(64) PRIMARY KEY CHECK (token_hash ~ '^[0-9a-f]{64}$'),
        admin_id bigint NOT NULL REFERENCES admin_user(id),
        csrf_hash varchar(64) NOT NULL CHECK (csrf_hash ~ '^[0-9a-f]{64}$'),
        created_at timestamptz NOT NULL DEFAULT now(),
        last_seen_at timestamptz NOT NULL DEFAULT now(),
        expires_at timestamptz NOT NULL,
        CHECK (created_at <= last_seen_at AND created_at < expires_at)
    )""")
    op.execute('CREATE INDEX admin_session_owner ON admin_session(admin_id)')
    op.execute("""CREATE TABLE audit_log (
        id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
        actor_id bigint REFERENCES admin_user(id), action varchar(64) NOT NULL,
        target_type varchar(64) NOT NULL, target_id bigint,
        reason varchar(256) NOT NULL, request_id varchar(80) NOT NULL,
        detail_json jsonb NOT NULL DEFAULT '{}' CHECK (jsonb_typeof(detail_json)='object'),
        created_at timestamptz NOT NULL DEFAULT now()
    )""")
    op.execute('CREATE INDEX audit_log_request ON audit_log(request_id)')
    # The isolated Compose fixture uses migrate/api; production uses migrator/app_runtime.
    op.execute("""DO $$ DECLARE r text := CASE WHEN current_user='migrate' THEN 'api' ELSE 'app_runtime' END;
    BEGIN
        EXECUTE format('GRANT SELECT, INSERT(username,password_hash), UPDATE(username,password_hash,enabled,must_change_password,deleted_at) ON admin_user TO %I',r);
        EXECUTE format('GRANT SELECT, INSERT, DELETE, UPDATE(last_seen_at) ON admin_session TO %I',r);
        EXECUTE format('GRANT SELECT, INSERT(actor_id,action,target_type,target_id,reason,request_id,detail_json) ON audit_log TO %I',r);
    END $$""")


def downgrade():
    for table in ('audit_log', 'admin_session', 'admin_user'):
        op.execute(f'DROP TABLE {table}')
