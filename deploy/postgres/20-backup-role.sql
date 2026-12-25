-- Read-only backup role for step 08. Idempotent; also applied to existing
-- volumes by `python3 deploy/recover.py backup`.
-- The role has no password: it is reachable only over the container's local
-- socket (trust), which keeps the credential out of images, env files and logs.
BEGIN;
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'backup_ro') THEN
        CREATE ROLE backup_ro LOGIN;
    END IF;
    EXECUTE format('GRANT CONNECT ON DATABASE %I TO backup_ro', current_database());
END
$$;
GRANT USAGE ON SCHEMA public TO backup_ro;
GRANT SELECT ON ALL TABLES IN SCHEMA public TO backup_ro;
GRANT SELECT ON ALL SEQUENCES IN SCHEMA public TO backup_ro;
-- Objects created later by migrations stay readable without a second grant.
ALTER DEFAULT PRIVILEGES FOR ROLE migrator IN SCHEMA public GRANT SELECT ON TABLES TO backup_ro;
ALTER DEFAULT PRIVILEGES FOR ROLE migrator IN SCHEMA public GRANT SELECT ON SEQUENCES TO backup_ro;
COMMIT;
