# 华中科技大学武汉校友会活动管理系统

0.1.0 当前交付：01 工程基础、02 账号权限与审计、02-UI 后台界面、03 会员与分会、04 活动与报名、05 Excel 导入、06 现场签到、07 活动抽奖、08 部署与恢复。会员自助登录、公开预报名、短信、支付和投票仍未开放。

## 开发启动

需要 Docker Engine、支持 `additional_contexts` 的 Compose v2 和可下载锁定依赖的网络。根目录的 `.env.example` 仅列参数，不含可用凭证。将其复制到本地 `.env`，设为仅本人可读；为三个 PG 角色分别生成不同随机值（可用 `openssl rand -hex 32`）。使用 URL 安全字符，不要提交或分享 `.env`。PG 初始化凭证仅在空卷首启时生效；更改已有卷的密码需要同步修改数据库角色。

若当前网络下载 PyPI 或 npm 较慢，可在 `.env` 里额外设置构建参数切换到就近镜像，例如：

```sh
PIP_INDEX_URL=https://pypi.tuna.tsinghua.edu.cn/simple
NPM_REGISTRY=https://registry.npmmirror.com
```

`PIP_EXTRA_INDEX_URL` 可按需补充。这里仅影响镜像构建时的 Python/Node 依赖下载；基础镜像仍按锁定镜像源与 digest 拉取，如需为 Docker Hub 配国内镜像加速，请在 Docker Desktop / daemon 层配置 registry mirror。

```sh
docker compose up -d --build web
docker compose ps -a
```

打开 <http://127.0.0.1:8080/admin> 查看工程状态；`/s/example` 与 `/screen/1` 是独立页面入口。只有 web 绑定本机端口，开发环境不是公网部署。`db` 健康后 `migrate` 执行一次并正常退出，随后 `api` 就绪，`web` 开始对外服务。停止用 `docker compose down`（保留卷）。生产 HTTPS 叠层与备份/恢复见后文。

## 演示数据与手工用例

[`usecase/`](usecase/README.md) 提供一套用虚构数据构造的演示活动、签到链接和抽奖奖项：[`usecase/test-data.json`](usecase/test-data.json) 定义数据，[`usecase/seed_test_data.py`](usecase/seed_test_data.py) 只通过后台 HTTP API 幂等写入（不直接改库，不创建签到/中奖记录），[`usecase/TEST_CASES.md`](usecase/TEST_CASES.md) 是签到、抽奖和后台管理的端到端手工用例。脚本的管理员密码通过环境变量或交互输入提供，**不要提交** `.env`、证书、备份或带有效签到 Token 的 `usecase/*.local.json`。

## 首次初始化与恢复

在项目根目录执行 `docker compose run --rm --no-deps migrate python -m app.ops init root-admin --ticket LOCAL_REVIEW_02`，按隐藏提示输入临时密码（12–128 字符，至少 5 种不同字符）；首次登录强制改密。重复初始化拒绝，不会覆盖账号。无需将超管密码写进 `.env`。本机请用支持安全回环地址的现代浏览器；非回环部署必须使用 HTTPS，并显式设定 `AEMS_ALLOWED_ORIGINS` 为实际站点来源，不能通配。

若遗失超管密码，先由两位授权人员批准、保存外部工单。由数据库运维使用同一命令将 `init` 改为 `recover`、用户名填原超管、`--ticket` 填真实审批编号。恢复仅操作原账号，撤销全部旧会话并留下审计；勿因响应不确定重复执行。应用内不提供此入口，命令本身不代替双人审批。

## 隔离验收

```sh
python3 deploy/check.py
sh backend/run-auth-acceptance.sh
```

此命令使用随机项目名、临时凭证、空卷与本机动态端口，检查首启、重建、分权、停库、错误 revision、恢复及 SPA/API 分流；退出时移除该次测试资源。不使用开发卷。后端事务测试见 [backend/README.md](backend/README.md)，前端构建和 API 客户端验证见 [frontend/README.md](frontend/README.md)。

## 生产 HTTPS 叠层

`deploy/compose.prod.yaml` 叠加在 `compose.yaml` 之上，落实单机生产约束：应用以非 root、只读根文件系统、`no-new-privileges` 运行，配置资源与日志上限，只有 `web` 发布端口并终止 TLS，`api` 与 `db` 仅在内网。需自备证书，演练可用 `sh deploy/tls/make-cert.sh <主机名>` 生成 30 天自签证书（`deploy/tls/*.crt|*.key` 已被忽略，生产请挂真实证书）。

```sh
sh deploy/tls/make-cert.sh localhost
docker compose -f compose.yaml -f deploy/compose.prod.yaml up -d --build
```

默认发布 `127.0.0.1:8443`；公网主机在 `.env` 设 `HTTPS_BIND=0.0.0.0`、`HTTPS_PORT=443` 并挂载真实证书。放行顺序为 `db` 就绪 → 一次性 `migrate` → `api` 就绪 → `web` 放行。`/api/v1/health/live` 不依赖数据库；`/api/v1/health/ready` 校验数据库与 `alembic_version`，未就绪时入口返回 503，迁移失败不发布新版。

## 备份与恢复

`deploy/recover.py` 生成可复核的备份集，并在隔离新项目、新卷上演练恢复，源服务保持运行、演练资源用完即删。

```sh
python3 deploy/recover.py backup
python3 deploy/recover.py restore --set deploy/backups/<UTC 时间戳>
```

`backup` 先排空写事务（写屏障），再以只读角色 `backup_ro`（无口令，仅容器本地 socket 可达，凭证不入镜像/环境/日志）执行 `pg_dump -Fc`，并写入 `manifest.json`：一致时间点、镜像名与 ID、`alembic_version`、dump 校验和、业务计数、逐场/逐奖台账与被引用附件摘要；源数据未通过完整性校验时拒绝生成。`restore` 校验清单与 dump 校验和，在新卷上 `pg_restore --exit-on-error`，核对 revision 与台账、重算对象摘要，并运行反例：被引用背景缺失、或背景字节与记录校验和不一致时必须判失败——缺件或被篡改的集即使业务计数相符也不得放行。

## 交接

- 后续模块使用 `require_operator` / `require_operator_write`；仅超管操作用 `require_super` / `require_super_write`。敏感写入与 `append_audit` 必须使用同一 Session 提交。审批未明确前不开放批量明细导出及结束活动更正。当前登录退避为单进程级，扩容需统一计数。
- 08 沿用 `web → api → db` 网络边界、一次性迁移作业、PG 数据卷及两个探针；生产以 `deploy/compose.prod.yaml` 叠加 TLS 与只读约束，备份集经 `deploy/recover.py` 生成并在隔离新卷演练。锁等待和 503 表示暂不可用，不代表会话已过期；备份集与证书不入版本库。
- [步骤 01 研发记录](系统文档/研发记录/0.1.0/研发历史/01-工程基础研发记录.md)列出本次提示词、实测结果和限制。
