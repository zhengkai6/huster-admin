# AEMS 前端基础

独立的 Vue 3 / TypeScript / Vite / Nuxt UI 静态 SPA，无 SSR。从本目录执行：

```sh
nvm use
npm ci
npm run dev
```

生产构建：`npm run build`（先类型检查，产物在 `dist/`）。构建后执行 `node scripts/check-preview.mjs`，用临时本机模拟 API 检查页面深链接以及代理透传的 503、JSON 404。该检查不验证真实数据库和迁移版本。

| 页面 | 行为 |
| --- | --- |
| `/`、`/admin` | 进入后台，同源 GET `/api/v1/status`；可手动重新检查 |
| `/admin/admins`、`/admin/audit` | 超管助理维护、只读审计；恢复会话并完成必改密前不请求列表，助理直访提示无权限 |
| `/s/:token` | 手机签到入口，本阶段不读取人员信息、不提交签到 |
| `/screen/:toolId` | 独立抽奖展示入口，本阶段不加载后台数据或候选池 |

各页面按需加载。浏览器不配置 API 域名。Vite 开发和预览代理默认为 `http://127.0.0.1:8000`，可用进程环境变量 `API_PROXY_TARGET` 覆盖，仅供代理读取。生产入口须先转发 `/api/v1` 及其子路径（保留状态码、响应体、请求 ID 和 Retry-After），再对页面导航回退 `index.html`。不将凭证写入前端环境变量。

## 前后端对接契约

- `GET /api/v1/status` 成功示例：`{"data":{"status":"ok"},"error":null,"request_id":"example"}`。只有 `data.status === 'ok'` 表示业务 API 已就绪。`live` 和 `ready` 是另外两个探针的返回值；缺少字符串 `status` 视为响应异常。数据库或迁移异常应返回 503。
- 列表请求使用 `page`（从 1 开始）和 `size`（默认 20，1–100），`pageQuery()` 验证参数。响应 `data` 为 `{ "items": [], "page": 1, "size": 20, "total": 0 }`，total 为当前筛选下的总数。
- 422 示例：`{"data":null,"error":{"code":"validation_error","message":"Unprocessable Entity","fields":[{"loc":["body","members",0,"name"],"type":"missing"}]},"request_id":"example"}`。页面逐条展示位置和校验类型，如 `body.members.0.name：missing`；不会把同一字段的多条错误合并。401 调用后台提供的会话失效回调；403/404/409 单独提示。429/503 可读取 `Retry-After`，不自动重放请求。
- 在本目录运行 `npm run test:api`，以与 `backend/app/main.py` 一致的 JSON 样例直接测试前端请求函数，不依赖后端进程。
- 02 接口以 `src/admin-api.ts` 为前端契约。登录、恢复会话、改密读取 `data.user` 和 `data.csrf_token`，最新令牌仅存内存。登录后的写请求使用 `X-CSRF-Token`；助理维护不提交角色。`scripts/api.test.mjs` 用模拟响应核对实际 fetch 参数，不代表后端授权或会话撤销已通过联验。
- 助理重置 `POST /admins/{id}/reset-password` 只发送 `{password}`；本人改密发送 `{old_password,new_password}`。账号写入返回单账号（含 `enabled`、`must_change_password`、`deleted_at`）。账号列表按 ID 升序、审计按 ID 降序，前端保留服务端顺序；越页保留空页与总数。审计详情展示 `detail_json`，空操作者表示离线操作。
- 请求 ID 优先读取 `X-Request-ID`，其次为响应的 `request_id`。前端不输出请求路径、签到令牌、请求体或原始异常。后续公开页面使用独立的解码函数，不复用后台实体。
