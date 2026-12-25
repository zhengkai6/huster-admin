# 02 账号、会话与审计契约

本模块不注册全局路由，不负责签发 Cookie。集成方在 `/api/v1` 下挂载一次 `app.accounts.build_router(require_super, require_super_write)`。两个参数均为 FastAPI 依赖；返回经过认证的 `admin_user.id: int`，不从业务请求体或自报身份头取值。没有默认鉴权实现。下列 security 侧行为为对接要求，不代表已实现。

## Security 对接

- 读依赖：校验会话仍存在、未超时、用户启用且未软删；未登录/失效为 401。非 SUPER 或待改密为 403。写依赖执行相同检查，并验证 CSRF token 和同源 Origin，不通过为 403。共用 `Depends(ready_session)` 请求级 Session；成功写由业务提交，失败应回滚。请求 ID 取 `request.state.request_id`。
- `admin_user`：`id bigint identity PK, username varchar(64) unique, password_hash text, role text, enabled bool, must_change_password bool, deleted_at timestamptz null`。新账号均启用且待改密。用户名按原值精确匹配，不规范化，不释放软删账号当前用户名。哈希为 argon2-cffi 的 Argon2id PHC 字符串；可复用 `accounts.hasher`、`valid_password(SecretStr(...))`。
- `admin_session`：`token_hash varchar(64) PK, admin_id bigint FK, csrf_hash varchar(64), created_at timestamptz default now(), last_seen_at timestamptz default now(), expires_at timestamptz`，全部非空。建议 security 固定 token 与 CSRF 的存储编码为 SHA-256 小写十六进制摘要，签发时 `expires_at=created_at+8h`；请求检查绝对期限及 `last_seen_at+30min`，只更新 `last_seen_at`。撤销直接删行，无 `revoked_at`；不得用缓存命中替代撤销检查。
- 登录签发与改密、停用、恢复必须按 **先锁账号、再操作会话** 的顺序串行。签发方在同事务 `SELECT ... FOR UPDATE` 后按最新哈希/状态验证，再插入会话，避免旧口令在重置提交后签出新会话。用户主动改密应更新哈希、解除待改密标记、调用 `revoke_sessions(db, admin_id)` 并审计，同事务提交。
- `audit_log`：`id bigint identity PK, actor_id bigint FK nullable, action varchar(64), target_type varchar(64), target_id bigint nullable, reason varchar(256), request_id varchar(80), detail_json jsonb object, created_at timestamptz default now()`，其余非空。`append_audit(db, *, actor_id, action, target_type, target_id, reason, request_id, detail)` 不提交。调用方只提供白名单化差异，不传整份请求、密码、哈希、Cookie 或 CSRF。线上 actor 是账号 ID，离线 actor 是 null。账号审计 action 为 `admin.create/edit/delete/reset_password`（公共前缀 `admin.`），reason 为对应动作后缀；离线为 `ops.init` / `ops.recover`，reason 为审批编号。
- 迁移 `0001_baseline → 0002_accounts`。部署和隔离测试均用 `migrator/app_runtime`。运行角色不能 DELETE 账号、改角色或改删审计；离线命令需要账号表所有者。迁移不建默认口令。降级会删除三表及其数据，预先备份。

## HTTP

成功：`{"data": ..., "error": null, "request_id": "..."}`。单账号返回字段 `id,username,role,enabled,must_change_password,deleted_at`，不回传凭证。分页 `data={items,page,size,total}`，`page` 默认为 1（1..2147483647），`size` 默认为 20（1..100），越页 `items=[]`。时间为带时区的 ISO 字符串。

| 方法与路径（均在 `/api/v1` 下） | 输入 | 成功 |
|---|---|---|
| GET `/admins` | `page,size` | 200；未软删账号，含禁用账号，id 升序 |
| POST `/admins` | `{username,password,role?:"ASSISTANT"}` | 201；新助理，待改密 |
| PATCH `/admins/{id}` | `{username?,enabled?}`，至少一项，不能为 null | 200；修改后的助理；传 false 撤销全部会话 |
| DELETE `/admins/{id}` | 无请求体 | 200；已软删的助理，enabled=false、deleted_at 非空，撤销全部会话 |
| POST `/admins/{id}/reset-password` | `{password}` | 200；同一助理，待改密，保留启停状态，撤销全部会话 |
| GET `/audit` | `page,size` | 200；全部审计字段，id 降序 |

用户名正则 `^[a-z0-9_.-]{3,64}$`；密码 12..128 个字符、至少 5 种不同字符，并拒绝 `valid_password` 中列举的常见口令。JSON 写入模型拒绝额外字段；`enabled` 仅接受 JSON 布尔值；路径 id 为正 bigint。操作超管目标 403；不存在或已软删 404；用户名冲突 409；输入不合法 422；数据库不可用 503。沿用 main 错误信封：`data=null,error={code,message[,fields]},request_id`；不依赖 message 区分失败。写操作与审计同事务，失败不留成功记录。

## 离线初始化与恢复

从 backend 环境运行（DATABASE_URL 为迁移所有者连接，先 `alembic upgrade head`）：

```sh
python -m app.ops init root-admin --ticket CHANGE_001
python -m app.ops recover root-admin --ticket INCIDENT_002
```

终端隐藏输入并确认临时密码。自动化可追加 `--password-stdin` 并从受限的临时 secret 文件重定向输入；不把口令写入参数、工单或日志。init 在已有超管时失败且不重置；recover 必须匹配原超管用户名，不能创建账号。双人授权在外部审批系统完成，命令只记录编号，不代验审批。操作者核对返回 request_id 与审计记录，安全交付临时密码，首次登录改密后移除 secret。成功退出 0，失败非零。不在应用启动时自动执行恢复。
