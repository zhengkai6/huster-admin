# AEMS API：工程基础与账号管理

以下命令从 `backend/` 执行。`0001_baseline` 是空基线，`0002_accounts` 增加账号、会话、审计表；发布 head 取自 Alembic 迁移目录。Python 3.12，PostgreSQL 15。API 不执行 DDL，应用重建不改变库版本。

## 启动与交接

准备内网 PostgreSQL，迁移角色 `migrator` 拥有目标 schema 的建表权限；运行角色 `app_runtime` 具有 CONNECT、schema USAGE 和迁移显式授予的业务权限。迁移后由版本表所有者执行 `GRANT SELECT ON public.alembic_version TO app_runtime`（根 Compose 的 migrate 作业已包含），不授予所有新表的默认读取权。两个作业各自从环境注入 `DATABASE_URL`，不共享凭证。`.env.example` 是格式示例，不自动加载。不要将含密码的 URL 写进镜像、日志或仓库。

```sh
docker build -t aems-api:0.1.0 .
# db-network 为已有的数据库网络，两个 env 文件由部署方从 secret 私下生成
docker run --rm --network db-network --env-file /private/migrate.env aems-api:0.1.0 alembic upgrade head
docker run --rm --network db-network --env-file /private/api.env -p 127.0.0.1:8000:8000 aems-api:0.1.0
```

本机开发也可在 Python 3.12 虚拟环境中 `pip install -r requirements-test.txt`，用迁移身份执行 `alembic upgrade head`，切换 API 身份后运行 `uvicorn app.main:app --port 8000 --no-access-log`。日志只留请求 ID、路由模板、耗时和状态码；反向代理也应关闭原始 URL 日志。

| GET 接口 | 契约 |
| --- | --- |
| `/api/v1/health/live` | 进程可响应即 200，不查询数据库 |
| `/api/v1/health/ready` | 可读取版本且恰为镜像唯一 head 时 200，否则 503 |
| `/api/v1/status` | 示例业务入口，与 ready 使用相同门禁 |
| `/api/v1/` 下未知路径 | JSON 404，不进入 SPA 回退 |

成功样例：`{"data":{"status":"ok"},"error":null,"request_id":"<id>"}`。失败时 `data` 为 null，`error` 有 `code` 和 `message`，422 另附 `fields`。响应头 `X-Request-ID` 与正文一致，由服务端生成。冲突用 409，限频用 429，数据库不可用用 503；入口不应将 503 当成登录过期。

后续模块将业务路由注册到受 `ready_session` 保护的 router；通过 `Depends(get_session)` 取得同一请求的 Session。服务层负责 commit/rollback，依赖退出时关闭 Session 并回滚未提交事务。连接池每进程最多 7 个连接，池等待和建连超时 3 秒，PG 锁等待 2 秒、语句超时 5 秒。新增模型登记到 `Base.metadata` 并在迁移环境导入，迁移串在唯一 head 后。

部署顺序：PG 就绪 → 单实例 `alembic upgrade head` 成功 → API ready 为 200 → 同源代理放行。探针访问内网 8000，不公开 DB 端口。API 自身无持久卷；开发/部署时持久化 PG 的 `/var/lib/postgresql/data`。同源代理应原样转发 `/api/v1` 及其子路径的状态和 JSON，不做首页回退。

## 复跑验证

```sh
docker compose -p aems02-contract-check -f compose.test.yaml up --build --exit-code-from tests
docker compose -p aems02-contract-check -f compose.test.yaml down
```

只对本次测试项目执行清理。测试 PG 使用独立内部网络、无映射端口、tmpfs 空库及测试专用角色；trust 认证仅用于该一次性测试网络，禁止作为部署配置。测试拒绝非约定测试 URL 或已有表的数据库。覆盖断连、空库、重复迁移、revision 偏离与在线恢复、错误响应和日志脱敏，以及服务层 commit 后测试外层事务仍能回滚。仅执行本机 `python -m pytest` 而未设置隔离测试库时，PG 相关用例会跳过，不算集成验收。

账号契约见 [02-contract.md](02-contract.md)。测试以部署同名角色执行真实 SQL，检查运行角色可追加、读取审计但不可 UPDATE、DELETE、TRUNCATE。两个并发初始化只有一个成功；两个获授权的恢复会串行作用于原超管，各留一条审计，最后提交的临时密码生效，不按工单去重。恢复成功后旧会话被撤销，必须改密。

根 `compose.yaml` 的 `migrate` 作业在迁移完成后会自动执行 `python -m app.bootstrap`。空库或尚无超管时，会写入默认超级管理员 `admin / 888888888888`，并强制 `must_change_password=true`；库中已有 `SUPER` 时跳过，不覆盖现有账号。这个默认口令仅用于 0.1.0 开发初始化，首次登录后应立即改密。
