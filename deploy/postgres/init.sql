\getenv migrate_password MIGRATE_PASSWORD
\getenv app_password APP_PASSWORD
BEGIN;
CREATE ROLE migrator LOGIN PASSWORD :'migrate_password';
CREATE ROLE app_runtime LOGIN PASSWORD :'app_password';
REVOKE ALL ON DATABASE aems FROM PUBLIC;
GRANT CONNECT ON DATABASE aems TO migrator, app_runtime;
REVOKE ALL ON SCHEMA public FROM PUBLIC;
GRANT USAGE, CREATE ON SCHEMA public TO migrator;
GRANT USAGE ON SCHEMA public TO app_runtime;
ALTER ROLE app_runtime SET lock_timeout = '5s';
ALTER ROLE migrator SET lock_timeout = '10s';
-- Future migrations explicitly grant DML on their business objects.
ALTER DEFAULT PRIVILEGES FOR ROLE migrator REVOKE EXECUTE ON FUNCTIONS FROM PUBLIC;
COMMIT;
