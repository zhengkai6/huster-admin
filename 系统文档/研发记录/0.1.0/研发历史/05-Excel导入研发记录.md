# 05 Excel 导入研发记录

## 1. 任务背景

- 版本：`0.1.0`
- 步骤：`05 Excel 导入`
- 目标：在后台壳内交付导入中心，支持会员导入与报名导入的模板下载、上传预检、批次详情、确认导入、错误明细下载和结果复盘。

## 2. 本轮提示词

### 2.1 用户原始要求

> 很好，步骤04审核通过，现在启动步骤05。实施完成后，在【系统文档/研发记录/0.1.0/研发历史】路径下，输出对应步骤的研发记录文档，记录实施过程、提示词和验证结果，完成后向我汇报，我审核通过后再进入下一步。

### 2.2 本轮实现约束

- 延续 `02-UI` 之后统一的 Nuxt UI Dashboard 风格。
- 完成步骤后先重建 Docker 镜像并重启服务，再向用户汇报。
- 默认超级管理员种子数据保持不变：`admin / 888888888888`，并继续要求 `must_change_password=true`。

## 3. 实施范围

### 3.1 后端

- 新增 `0005_imports` 迁移，创建：
  - `import_batch`
  - `import_row`
- 新增 `backend/app/imports.py`，交付以下接口：
  - `GET /api/v1/import-center/overview`
  - `GET /api/v1/import-batches`
  - `GET /api/v1/import-batches/{id}`
  - `GET /api/v1/import-batches/{id}/errors`
  - `GET /api/v1/import-templates/{kind}`
  - `POST /api/v1/import-preview`
  - `POST /api/v1/import-batches/{id}/confirm`
- 在 `backend/app/main.py` 挂载导入中心路由。
- 在上传预检阶段实现：
  - 仅接受真实 `.xlsx`
  - 10 MB 文件限制
  - 5000 数据行限制
  - OOXML/ZIP 结构校验
  - 拒绝宏、外部链接和公式
  - 批次内“首个合法同号行优先”
  - 使用 Python 标准库 `zipfile + xml.etree.ElementTree` 解析 `.xlsx`
- 在确认导入阶段实现：
  - 同批同键回放
  - 完成批次换键冲突
  - 过期批次拒绝继续确认
  - 会员导入按唯一手机号跳过旧档，不覆盖、不自动恢复软删
  - 报名导入按 `(event_id, phone_norm)` 唯一约束跳过重复

### 3.2 前端

- 新增 `frontend/src/components/ImportCenter.vue`。
- 在 `frontend/src/pages/Admin.vue` 用真实导入中心替换原占位页。
- 扩展 `frontend/src/admin-api.ts`：
  - 导入中心概览、批次列表、批次详情
  - 文件内容转 `base64` 后经 JSON 请求上传预检
  - 模板和错误明细二进制下载
- 扩展 `frontend/src/api.ts`，补充：
  - 二进制下载请求支持
- 更新 `frontend/scripts/api.test.mjs` 覆盖步骤05接口契约。

### 3.3 文档

- 更新：
  - `系统文档/研发记录/0.1.0/05-Excel导入.md`
  - `系统文档/研发记录/0.1.0/00-实施清单总览.md`
- 新增本研发记录文档。

## 4. 关键实现说明

### 4.1 导入中心改为批次工作区

- 不再把导入做成一次性弹窗。
- 页面结构改成：
  - 统计卡片
  - 批次列表
  - 批次详情
- 预检与确认明确分离，避免“上传成功就等于写库”的误解。

### 4.2 模板下载与错误明细下载

- 后端直接生成真实 `.xlsx` 模板，分别提供会员模板和报名模板。
- 错误明细导出为 CSV，并对公式前缀字符做转义，避免打开后被表格公式执行。

### 4.3 预检规则

- 前端读取本地 `.xlsx` 文件后转为 `base64`，以 JSON 请求发送到 `import-preview`。
- 后端不额外引入 Excel 解析依赖，直接使用标准库解析 OOXML ZIP 包和工作表 XML。
- 会员模板字段：
  - `姓名`
  - `手机号`
  - `性别`
  - `单位`
  - `华科就读专业`
  - `毕业年份`
  - `所属分会`
  - `会员类型`
- 报名模板字段：
  - `姓名`
  - `手机号`
  - `华科就读专业`
  - `毕业年份`
- 分会支持 `;` / `；` 分隔并去重。
- 未知或停用分会、会员类型会在预检阶段直接报错。
- 预检只落 `import_batch` / `import_row`，不写业务表。

### 4.4 确认导入与回放

- 会员导入只锁批次，不锁活动。
- 报名导入先锁活动，再确认活动当前仍处于可写状态。
- 批次确认使用 `confirm_key` 实现同批同键回放。
- 已完成批次若换键或复用其他批次的键，返回 `409`。
- 过期批次会转为 `EXPIRED`，并清空暂存行后拒绝继续确认。

## 5. 过程中修复与调整

- 修复了导入中心上传协议的收口问题，最终统一为“前端 `base64` + JSON、后端标准库解析 `.xlsx`”这一条链路，避免 Docker 构建额外依赖导致测试镜像长期卡在安装阶段。
- 修复了步骤05前端新增类型定义的 TypeScript 报错，确保 `npm run build` 通过。
- 将步骤05后端契约测试中的 Excel 造数改为标准库生成 `.xlsx`，移除了 `openpyxl` 测试依赖。
- 收紧了步骤05后端契约测试断言，避免被前置步骤遗留的会员/报名测试数据干扰。
- 为后端 Docker 镜像安装阶段补充了 `pip` 超时与重试参数，降低网络波动导致的构建失败概率。
- 在 live 验收中发现模板下载接口因中文文件名未做 RFC 5987 编码而返回 `500`，随后将 `Content-Disposition filename*` 改为 URL 编码输出并重新完成镜像重建。
- 由于本机本轮完整 `docker compose up --build -d --force-recreate` 在 PyPI 下载阶段长时间卡住，最终改为复用现有运行镜像依赖层，分别增量重建 `huster-admin-migrate`、`huster-admin-api`、`huster-admin-web`，再执行强制重建与重启，确保 `localhost` 已切到最新代码。

## 6. 验证记录

> 以下结果在本轮收口时补齐。

| 验证项 | 结果 |
|---|---|
| 前端 API 契约测试 | 已通过，`npm run test:api` 结果 `9/9` |
| 前端生产构建 | 已通过，`npm run build` 成功产出最新 `dist/` |
| 后端隔离契约测试 | 已通过，复用已构建 `backend-tests` 镜像挂载当前源码执行 `python -m pytest -q tests/test_contract.py`，结果 `4 passed` |
| Docker 重建与 `localhost` 验收 | 已通过：完成 `huster-admin-migrate`、`huster-admin-api`、`huster-admin-web` 最新镜像重建，并执行 `docker compose up -d --force-recreate --no-build migrate api web`；随后在 `http://localhost:8080/admin` 完成浏览器登录验收，确认可进入“导入中心”页面，`/api/v1/health/ready`、`/api/v1/import-center/overview`、`/api/v1/import-batches` 与 `/api/v1/import-templates/member` 经 `localhost` 访问均返回 `200`，模板下载成功，浏览器控制台无错误。 |

## 7. 本轮产出清单

- `backend/app/imports.py`
- `backend/app/main.py`
- `backend/migrations/versions/0005_imports.py`
- `backend/requirements.txt`
- `backend/tests/test_contract.py`
- `frontend/src/api.ts`
- `frontend/src/admin-api.ts`
- `frontend/src/components/ImportCenter.vue`
- `frontend/src/pages/Admin.vue`
- `frontend/src/components/DashboardHome.vue`
- `frontend/scripts/api.test.mjs`
- `系统文档/研发记录/0.1.0/05-Excel导入.md`
- `系统文档/研发记录/0.1.0/00-实施清单总览.md`
- `系统文档/研发记录/0.1.0/研发历史/05-Excel导入研发记录.md`
