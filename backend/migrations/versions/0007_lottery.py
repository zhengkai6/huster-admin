"""Lottery tools for step 07."""
from alembic import op

revision = '0007_lottery'
down_revision = '0006_checkin_resign_grants'
branch_labels = None
depends_on = None


def upgrade():
    op.execute('ALTER TABLE event_tool ADD CONSTRAINT event_tool_event_id_id_key UNIQUE(event_id, id)')
    op.execute('ALTER TABLE event_checkin ADD CONSTRAINT event_checkin_event_id_id_key UNIQUE(event_id, id)')

    op.execute("""CREATE TABLE lottery_background (
        asset_key varchar(64) PRIMARY KEY,
        event_id bigint NOT NULL REFERENCES event(id),
        tool_id bigint NOT NULL,
        file_name varchar(120) NOT NULL,
        content_type varchar(32) NOT NULL,
        byte_size integer NOT NULL CHECK (byte_size > 0 AND byte_size <= 5242880),
        sha256 char(64) NOT NULL,
        content bytea NOT NULL,
        created_at timestamptz NOT NULL DEFAULT now(),
        FOREIGN KEY (event_id, tool_id) REFERENCES event_tool(event_id, id)
    )""")
    op.execute('CREATE INDEX lottery_background_lookup ON lottery_background(event_id, tool_id, created_at DESC)')

    op.execute("""CREATE TABLE lottery_prize (
        id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
        event_id bigint NOT NULL,
        tool_id bigint NOT NULL,
        name varchar(120) NOT NULL,
        description varchar(256),
        quota integer NOT NULL CHECK (quota > 0),
        sort_no integer NOT NULL CHECK (sort_no > 0),
        created_at timestamptz NOT NULL DEFAULT now(),
        updated_at timestamptz NOT NULL DEFAULT now(),
        UNIQUE(event_id, id),
        UNIQUE(event_id, tool_id, sort_no),
        FOREIGN KEY (event_id, tool_id) REFERENCES event_tool(event_id, id)
    )""")
    op.execute('CREATE INDEX lottery_prize_lookup ON lottery_prize(event_id, tool_id, sort_no, updated_at DESC)')

    op.execute("""CREATE TABLE lottery_draw (
        id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
        event_id bigint NOT NULL REFERENCES event(id),
        tool_id bigint NOT NULL,
        prize_id bigint NOT NULL,
        operator_id bigint NOT NULL REFERENCES admin_user(id),
        request_key varchar(80) NOT NULL,
        draw_count integer NOT NULL CHECK (draw_count > 0),
        candidate_count integer NOT NULL CHECK (candidate_count >= 0),
        payload_hash char(64) NOT NULL,
        created_at timestamptz NOT NULL DEFAULT now(),
        UNIQUE(event_id, id),
        UNIQUE(event_id, request_key),
        FOREIGN KEY (event_id, tool_id) REFERENCES event_tool(event_id, id),
        FOREIGN KEY (event_id, prize_id) REFERENCES lottery_prize(event_id, id)
    )""")
    op.execute('CREATE INDEX lottery_draw_lookup ON lottery_draw(event_id, tool_id, prize_id, created_at DESC)')

    op.execute("""CREATE TABLE lottery_winner (
        id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
        event_id bigint NOT NULL REFERENCES event(id),
        draw_id bigint NOT NULL,
        checkin_id bigint NOT NULL,
        ordinal integer NOT NULL CHECK (ordinal > 0),
        revoked_at timestamptz,
        revoke_reason varchar(256),
        created_at timestamptz NOT NULL DEFAULT now(),
        UNIQUE(event_id, id),
        UNIQUE(draw_id, ordinal),
        FOREIGN KEY (event_id, draw_id) REFERENCES lottery_draw(event_id, id),
        FOREIGN KEY (event_id, checkin_id) REFERENCES event_checkin(event_id, id)
    )""")
    op.execute("""CREATE UNIQUE INDEX lottery_winner_active_unique
        ON lottery_winner(event_id, checkin_id) WHERE revoked_at IS NULL""")
    op.execute('CREATE INDEX lottery_winner_lookup ON lottery_winner(event_id, draw_id, revoked_at, ordinal)')

    op.execute("""DO $$ DECLARE r text := CASE WHEN current_user='migrate' THEN 'api' ELSE 'app_runtime' END;
    BEGIN
        EXECUTE format('GRANT SELECT, INSERT(asset_key,event_id,tool_id,file_name,content_type,byte_size,sha256,content), UPDATE(file_name,content_type,byte_size,sha256,content) ON lottery_background TO %I', r);
        EXECUTE format('GRANT SELECT, INSERT(event_id,tool_id,name,description,quota,sort_no), UPDATE(name,description,quota,sort_no,updated_at) ON lottery_prize TO %I', r);
        EXECUTE format('GRANT SELECT, INSERT(event_id,tool_id,prize_id,operator_id,request_key,draw_count,candidate_count,payload_hash) ON lottery_draw TO %I', r);
        EXECUTE format('GRANT SELECT, INSERT(event_id,draw_id,checkin_id,ordinal,revoked_at,revoke_reason), UPDATE(revoked_at,revoke_reason) ON lottery_winner TO %I', r);
    END $$""")


def downgrade():
    for statement in (
        'DROP INDEX lottery_winner_lookup',
        'DROP INDEX lottery_winner_active_unique',
        'DROP TABLE lottery_winner',
        'DROP INDEX lottery_draw_lookup',
        'DROP TABLE lottery_draw',
        'DROP INDEX lottery_prize_lookup',
        'DROP TABLE lottery_prize',
        'DROP INDEX lottery_background_lookup',
        'DROP TABLE lottery_background',
        'ALTER TABLE event_checkin DROP CONSTRAINT event_checkin_event_id_id_key',
        'ALTER TABLE event_tool DROP CONSTRAINT event_tool_event_id_id_key',
    ):
        op.execute(statement)
