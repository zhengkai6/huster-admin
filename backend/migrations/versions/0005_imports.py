"""Import center batches for step 05."""
from alembic import op

revision = '0005_imports'
down_revision = '0004_events'
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""CREATE TABLE import_batch (
        id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
        owner_id bigint NOT NULL REFERENCES admin_user(id),
        import_type varchar(16) NOT NULL CHECK (import_type IN ('MEMBER','REGISTRATION')),
        event_id bigint REFERENCES event(id),
        template_version varchar(16) NOT NULL DEFAULT '0.1.0',
        file_name varchar(255) NOT NULL,
        file_digest char(64) NOT NULL,
        total_rows integer NOT NULL DEFAULT 0 CHECK (total_rows >= 0),
        valid_rows integer NOT NULL DEFAULT 0 CHECK (valid_rows >= 0),
        duplicate_rows integer NOT NULL DEFAULT 0 CHECK (duplicate_rows >= 0),
        error_rows integer NOT NULL DEFAULT 0 CHECK (error_rows >= 0),
        result_created integer NOT NULL DEFAULT 0 CHECK (result_created >= 0),
        result_skipped integer NOT NULL DEFAULT 0 CHECK (result_skipped >= 0),
        result_errors integer NOT NULL DEFAULT 0 CHECK (result_errors >= 0),
        status varchar(16) NOT NULL DEFAULT 'PREVIEWED' CHECK (status IN ('PREVIEWED','COMPLETED','EXPIRED')),
        confirm_key char(32),
        payload_digest char(64),
        expires_at timestamptz NOT NULL,
        completed_at timestamptz,
        created_at timestamptz NOT NULL DEFAULT now(),
        updated_at timestamptz NOT NULL DEFAULT now(),
        CHECK ((import_type='MEMBER' AND event_id IS NULL) OR (import_type='REGISTRATION' AND event_id IS NOT NULL)),
        CHECK (total_rows = valid_rows + duplicate_rows + error_rows)
    )""")
    op.execute('CREATE INDEX import_batch_lookup ON import_batch(owner_id, status, created_at DESC)')
    op.execute('CREATE UNIQUE INDEX import_batch_confirm_key_unique ON import_batch(owner_id, confirm_key) WHERE confirm_key IS NOT NULL')

    op.execute("""CREATE TABLE import_row (
        id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
        batch_id bigint NOT NULL REFERENCES import_batch(id),
        row_no integer NOT NULL CHECK (row_no >= 2),
        phone_norm varchar(16),
        payload_json jsonb NOT NULL DEFAULT '{}'::jsonb,
        preview_status varchar(16) NOT NULL CHECK (preview_status IN ('VALID','DUPLICATE','ERROR')),
        confirm_status varchar(24) CHECK (confirm_status IN ('CREATED','SKIPPED_DUPLICATE','ERROR')),
        error_text varchar(512),
        created_at timestamptz NOT NULL DEFAULT now(),
        updated_at timestamptz NOT NULL DEFAULT now(),
        UNIQUE(batch_id, row_no)
    )""")
    op.execute('CREATE INDEX import_row_batch_lookup ON import_row(batch_id, preview_status, row_no)')

    op.execute("""DO $$ DECLARE r text := CASE WHEN current_user='migrate' THEN 'api' ELSE 'app_runtime' END;
    BEGIN
        EXECUTE format('GRANT SELECT, INSERT(owner_id,import_type,event_id,template_version,file_name,file_digest,total_rows,valid_rows,duplicate_rows,error_rows,result_created,result_skipped,result_errors,status,confirm_key,payload_digest,expires_at,completed_at,updated_at), UPDATE(status,confirm_key,payload_digest,result_created,result_skipped,result_errors,completed_at,updated_at) ON import_batch TO %I', r);
        EXECUTE format('GRANT SELECT, INSERT(batch_id,row_no,phone_norm,payload_json,preview_status,confirm_status,error_text,updated_at), UPDATE(confirm_status,error_text,updated_at), DELETE ON import_row TO %I', r);
    END $$""")


def downgrade():
    for table in ('import_row', 'import_batch'):
        op.execute(f'DROP TABLE {table}')
