"""Events and registrations for step 04."""
from alembic import op

revision = '0004_events'
down_revision = '0003_members'
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""CREATE TABLE event (
        id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
        name varchar(120) NOT NULL,
        venue varchar(120) NOT NULL,
        description varchar(1000),
        timezone varchar(64) NOT NULL DEFAULT 'Asia/Shanghai',
        start_at timestamptz NOT NULL,
        end_at timestamptz NOT NULL,
        checkin_start timestamptz NOT NULL,
        checkin_end timestamptz NOT NULL,
        status varchar(16) NOT NULL DEFAULT 'DRAFT' CHECK (status IN ('DRAFT','PUBLISHED','ENDED','CANCELLED')),
        allow_walk_in boolean NOT NULL DEFAULT false,
        token_digest char(64),
        token_version integer NOT NULL DEFAULT 1 CHECK (token_version >= 1),
        token_expires_at timestamptz,
        created_at timestamptz NOT NULL DEFAULT now(),
        updated_at timestamptz NOT NULL DEFAULT now(),
        CHECK (start_at < end_at),
        CHECK (checkin_start < checkin_end),
        CHECK (checkin_end <= end_at)
    )""")
    op.execute('CREATE INDEX event_status_time_lookup ON event(status, start_at, end_at)')

    op.execute("""CREATE TABLE event_registration (
        id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
        event_id bigint NOT NULL REFERENCES event(id),
        name varchar(64) NOT NULL,
        phone_norm varchar(16) NOT NULL CHECK (phone_norm ~ '^\\+861[3-9][0-9]{9}$'),
        major varchar(120),
        graduation_year integer CHECK (graduation_year BETWEEN 1900 AND 2100),
        entry_method varchar(16) NOT NULL CHECK (entry_method IN ('SELECT','MANUAL','IMPORT','WALK_IN')),
        deleted_at timestamptz,
        created_at timestamptz NOT NULL DEFAULT now(),
        updated_at timestamptz NOT NULL DEFAULT now(),
        UNIQUE(event_id, id),
        UNIQUE(event_id, phone_norm)
    )""")
    op.execute('CREATE INDEX event_registration_lookup ON event_registration(event_id, deleted_at, updated_at)')

    op.execute("""CREATE TABLE event_checkin (
        id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
        event_id bigint NOT NULL,
        registration_id bigint NOT NULL,
        name varchar(64) NOT NULL,
        phone_norm varchar(16) NOT NULL CHECK (phone_norm ~ '^\\+861[3-9][0-9]{9}$'),
        major varchar(120),
        graduation_year integer CHECK (graduation_year BETWEEN 1900 AND 2100),
        checked_at timestamptz NOT NULL DEFAULT now(),
        revoked_at timestamptz,
        revoke_reason varchar(256),
        receipt_version integer NOT NULL DEFAULT 1 CHECK (receipt_version >= 1),
        device_digest char(64),
        created_at timestamptz NOT NULL DEFAULT now(),
        UNIQUE(registration_id),
        UNIQUE(event_id, registration_id),
        FOREIGN KEY (event_id, registration_id) REFERENCES event_registration(event_id, id)
    )""")
    op.execute('CREATE INDEX event_checkin_lookup ON event_checkin(event_id, revoked_at, checked_at)')

    op.execute("""CREATE TABLE event_tool (
        id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
        event_id bigint NOT NULL REFERENCES event(id),
        tool_type varchar(32) NOT NULL,
        name varchar(120) NOT NULL,
        enabled boolean NOT NULL DEFAULT true,
        config_json jsonb NOT NULL DEFAULT '{}'::jsonb,
        background_key varchar(256),
        created_at timestamptz NOT NULL DEFAULT now(),
        updated_at timestamptz NOT NULL DEFAULT now()
    )""")
    op.execute('CREATE INDEX event_tool_lookup ON event_tool(event_id, enabled, updated_at)')

    op.execute("""DO $$ DECLARE r text := CASE WHEN current_user='migrate' THEN 'api' ELSE 'app_runtime' END;
    BEGIN
        EXECUTE format('GRANT SELECT, INSERT(name,venue,description,timezone,start_at,end_at,checkin_start,checkin_end,status,allow_walk_in,token_digest,token_version,token_expires_at), UPDATE(name,venue,description,timezone,start_at,end_at,checkin_start,checkin_end,status,allow_walk_in,token_digest,token_version,token_expires_at,updated_at) ON event TO %I', r);
        EXECUTE format('GRANT SELECT, INSERT(event_id,name,phone_norm,major,graduation_year,entry_method,deleted_at), UPDATE(name,phone_norm,major,graduation_year,deleted_at,updated_at) ON event_registration TO %I', r);
        EXECUTE format('GRANT SELECT, INSERT(event_id,registration_id,name,phone_norm,major,graduation_year,checked_at,revoked_at,revoke_reason,receipt_version,device_digest), UPDATE(name,phone_norm,major,graduation_year,checked_at,revoked_at,revoke_reason,receipt_version,device_digest) ON event_checkin TO %I', r);
        EXECUTE format('GRANT SELECT, INSERT(event_id,tool_type,name,enabled,config_json,background_key), UPDATE(tool_type,name,enabled,config_json,background_key,updated_at) ON event_tool TO %I', r);
    END $$""")


def downgrade():
    for table in ('event_tool', 'event_checkin', 'event_registration', 'event'):
        op.execute(f'DROP TABLE {table}')
