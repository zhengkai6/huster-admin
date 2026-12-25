"""Members, branches and member types for step 03."""
from alembic import op

revision = '0003_members'
down_revision = '0002_accounts'
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""CREATE TABLE branch (
        id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
        name varchar(64) NOT NULL UNIQUE,
        contact varchar(64),
        remark varchar(256),
        enabled boolean NOT NULL DEFAULT true,
        created_at timestamptz NOT NULL DEFAULT now(),
        updated_at timestamptz NOT NULL DEFAULT now()
    )""")
    op.execute("""CREATE TABLE dict_item (
        id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
        dict_code varchar(32) NOT NULL,
        item_code varchar(64) NOT NULL,
        label varchar(64) NOT NULL,
        sort_no integer NOT NULL DEFAULT 0,
        enabled boolean NOT NULL DEFAULT true,
        created_at timestamptz NOT NULL DEFAULT now(),
        updated_at timestamptz NOT NULL DEFAULT now(),
        UNIQUE(dict_code, item_code),
        UNIQUE(dict_code, label)
    )""")
    op.execute("""CREATE TABLE member (
        id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
        name varchar(64) NOT NULL,
        phone_norm varchar(16) NOT NULL UNIQUE CHECK (phone_norm ~ '^\\+861[3-9][0-9]{9}$'),
        gender varchar(16) NOT NULL CHECK (gender IN ('MALE','FEMALE')),
        employer varchar(120),
        major varchar(120),
        graduation_year integer CHECK (graduation_year BETWEEN 1900 AND 2100),
        type_id bigint REFERENCES dict_item(id),
        enabled boolean NOT NULL DEFAULT true,
        deleted_at timestamptz,
        version integer NOT NULL DEFAULT 1 CHECK (version >= 1),
        created_at timestamptz NOT NULL DEFAULT now(),
        updated_at timestamptz NOT NULL DEFAULT now(),
        CHECK (deleted_at IS NULL OR NOT enabled)
    )""")
    op.execute("""CREATE TABLE member_branch (
        member_id bigint NOT NULL REFERENCES member(id),
        branch_id bigint NOT NULL REFERENCES branch(id),
        created_at timestamptz NOT NULL DEFAULT now(),
        PRIMARY KEY(member_id, branch_id)
    )""")
    op.execute('CREATE INDEX member_branch_lookup ON member_branch(branch_id, member_id)')
    op.execute("""INSERT INTO dict_item(dict_code, item_code, label, sort_no, enabled) VALUES
        ('MEMBER_TYPE', 'ALUMNI', '校友', 10, true),
        ('MEMBER_TYPE', 'SECRETARY_GENERAL', '秘书长', 20, true),
        ('MEMBER_TYPE', 'DIRECTOR', '理事', 30, true),
        ('MEMBER_TYPE', 'PRESIDENT', '会长', 40, true)""")
    op.execute("""DO $$ DECLARE r text := CASE WHEN current_user='migrate' THEN 'api' ELSE 'app_runtime' END;
    BEGIN
        EXECUTE format('GRANT SELECT, INSERT(name,contact,remark,enabled), UPDATE(name,contact,remark,enabled,updated_at) ON branch TO %I', r);
        EXECUTE format('GRANT SELECT, INSERT(dict_code,item_code,label,sort_no,enabled), UPDATE(label,sort_no,enabled,updated_at) ON dict_item TO %I', r);
        EXECUTE format('GRANT SELECT, INSERT(name,phone_norm,gender,employer,major,graduation_year,type_id,enabled), UPDATE(name,phone_norm,gender,employer,major,graduation_year,type_id,enabled,deleted_at,version,updated_at) ON member TO %I', r);
        EXECUTE format('GRANT SELECT, INSERT, DELETE ON member_branch TO %I', r);
    END $$""")


def downgrade():
    for table in ('member_branch', 'member', 'dict_item', 'branch'):
        op.execute(f'DROP TABLE {table}')
