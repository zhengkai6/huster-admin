# usecase：演示数据与签到/抽奖手工用例

本目录把本地演示用的虚构数据、可重复执行的初始化脚本和手工测试用例放进仓库，方便新环境一键复现“会员 → 活动报名 → 现场签到 → 活动抽奖”的完整体验。全部数据均为虚构测试数据，不包含任何真实个人信息、口令、Cookie、私钥、证书或本机路径。

## 目录

| 文件 | 说明 |
| --- | --- |
| [`test-data.json`](test-data.json) | 演示数据定义（2 个分会、3 个会员、2 个活动、5 条报名、3 个抽奖工具、5 个奖项）。不含时间戳和口令，签到窗口按运行时刻动态生成 |
| [`seed_test_data.py`](seed_test_data.py) | 只用 Python 标准库、通过后台 HTTP API 幂等写入演示数据的脚本；不直接操作数据库，不创建签到和抽奖记录 |
| [`TEST_CASES.md`](TEST_CASES.md) | 签到、抽奖、数据初始化与审计的手工测试用例（含前置条件、步骤、预期结果） |

## 数据总览

### 分会与会员

| 姓名 | 手机号（虚构） | 性别 | 专业 | 毕业年份 | 会员类型 | 所属分会 |
| --- | --- | --- | --- | --- | --- | --- |
| 张华 | 13800000001 | 男 | 计算机科学与技术 | 2010 | 理事 | 光谷分会、汉口分会 |
| 李敏 | 13800000002 | 女 | 软件工程 | 2015 | 校友 | 光谷分会 |
| 王强 | 13800000003 | 男 | 电子信息工程 | 2012 | 秘书长 | 汉口分会 |

新增分会：**光谷分会**、**汉口分会**。会员类型沿用系统预置的“校友 / 秘书长 / 理事 / 会长”。

### 活动

| 活动 | 是否允许现场补录 | 预置报名 | 抽奖工具与奖项 |
| --- | --- | --- | --- |
| 2026 校友会迎新年联谊会（测试活动） | 允许 | 张华、李敏、王强 | 主会场抽奖：一等奖 1 名、二等奖 2 名；分会场抽奖：互动奖 2 名 |
| 2026 华科武汉校友会 AI 行业沙龙（测试活动） | 不允许 | 张华、李敏 | 沙龙抽奖：特等奖 1 名、幸运奖 2 名 |

- 活动默认为 `PUBLISHED`，签到窗口为脚本运行时刻前 30 分钟至 7 天后（`Asia/Shanghai`），签到窗口与活动时间一致。
- 签到二维码/链接由系统生成：每个活动首次运行脚本时会调用“轮换签到码”创建令牌；之后重复运行默认**不轮换**，避免让已打印/已分享的二维码失效。只有传入 `--rotate-checkin-token` 才会强制轮换。
- 脚本不创建签到记录、不执行抽奖；新环境运行时两个活动的有效签到数和抽奖候选人数都为 0。

## 前置条件

- 已按根目录 [README](../README.md) 启动服务（`docker compose up -d --build` 或已有的 HTTPS 叠层），且 `/api/v1/health/ready` 返回 `ready`。
- 已有可登录的管理员账号（`OPERATOR` 或 `SUPER` 均可写入演示数据；撤奖需要 `SUPER`）。
- 管理员已完成首次登录改密（`must_change_password=false`），否则脚本会提示先改密并退出。
- Python 3.10+（推荐 Python 3.12，与后端一致）。脚本不依赖第三方包，不需要设置 `PYTHONPATH`。
- 如果服务通过 HTTPS + 自签证书访问，请加 `--insecure`（仅本地演示）或 `--ca-file` 指定 CA 证书。**服务启用 HTTPS 后 `--base-url` 必须写 `https://...`**：写 `http://...` 会被入口 301 到 HTTPS，POST 变成 GET；脚本检测到重定向会直接报错并提示改成正确的地址。
- 如果站点用了非默认的对外来源地址，请确认后端的 `AEMS_ALLOWED_ORIGINS` 包含脚本访问的 origin（例如 `https://192.168.1.10:8080`），并且 `--public-origin` 与之一致，否则登录/写入会返回 403，签到链接也会指向错误地址。

## 运行脚本

Linux / macOS / Git Bash：

```sh
# 本机 HTTP（开发栈默认只绑定 127.0.0.1:8080）
AEMS_ADMIN_PASSWORD='<管理员密码>' \
  python3 usecase/seed_test_data.py \
  --base-url http://127.0.0.1:8080 \
  --output usecase/test-data.local.json

# 局域网 HTTPS（自签证书）
AEMS_ADMIN_PASSWORD='<管理员密码>' \
  python3 usecase/seed_test_data.py \
  --base-url https://192.168.1.10:8080 \
  --public-origin https://192.168.1.10:8080 \
  --insecure \
  --output usecase/test-data.local.json
```

Windows PowerShell：

```powershell
$env:AEMS_ADMIN_PASSWORD = '<管理员密码>'
python usecase\seed_test_data.py `
  --base-url https://192.168.1.10:8080 `
  --public-origin https://192.168.1.10:8080 `
  --insecure `
  --output usecase\test-data.local.json
Remove-Item Env:AEMS_ADMIN_PASSWORD
```

- 不传 `--admin-password` / `AEMS_ADMIN_PASSWORD` 时，脚本会在终端交互式询问密码（不回显）。
- `--output` 写出的汇总 JSON 含当前有效的签到链接（带 Token），**不要提交到版本库**；`.gitignore` 已忽略 `usecase/*.local.json` 和 `usecase/output/`。
- 不带 `--output` 时只打印汇总，不落盘。

### 可用参数

| 参数 | 环境变量 | 默认值 | 说明 |
| --- | --- | --- | --- |
| `--base-url` | `AEMS_BASE_URL` | `http://127.0.0.1:8080` | 后台/API 站点地址；脚本的 origin/Referer 也取自这里 |
| `--public-origin` | `AEMS_PUBLIC_ORIGIN` | 同 `--base-url` | 生成签到链接、大屏链接使用的对外地址（例如局域网 HTTPS 地址） |
| `--admin-username` | `AEMS_ADMIN_USERNAME` | `admin` | 管理员账号 |
| `--admin-password` | `AEMS_ADMIN_PASSWORD` | 无（交互输入） | 管理员密码；不要写进脚本或提交到仓库 |
| `--ca-file` | `AEMS_CA_FILE` | 空 | 自建 CA 证书路径 |
| `--insecure` | — | 关闭 | 跳过 HTTPS 证书校验，仅用于本地自签证书 |
| `--rotate-checkin-token` | — | 关闭 | 强制轮换所有活动的签到码（旧链接/二维码立即失效） |
| `--fixture` | — | `usecase/test-data.json` | 指定其他演示数据 JSON（结构需一致） |
| `--output` | — | 空 | 把汇总写入文件；建议使用 `*.local.json` |

## 幂等与行为说明

- **分会**按名称、**会员**按手机号（规范化后的 `+86` 号码）、**活动**按名称、**报名**按活动 + 手机号、**抽奖工具**按活动 + 名称、**奖项**按工具 + 名称匹配；已存在就复用，不重复创建，也不覆盖已有配置。
- 段落中的旧对象如果状态异常（例如活动已结束、报名已删除），脚本会给出警告或明确报错，不会偷偷改数据。
- 已存在的活动如果是 `DRAFT`，脚本会调用发布接口；若活动已经 `ENDED` / `CANCELLED`，脚本会提示当前不可签到，需要另行新建活动或重置演示环境。
- 已有签到码的活动默认保留原 Token；只有第一次创建签到码或显式传入 `--rotate-checkin-token` 才调用 `/events/{id}/checkin-tool/rotate`。
- 所有写操作都走后台 HTTP API，带 `Origin`、会话 Cookie 和 `X-CSRF-Token`，因此会像界面操作一样留下审计记录。
- 脚本不会修改管理员密码、不会创建默认超管、不会删除任何数据，也不会读取或写入数据库。

## 运行后怎么用

1. 打开后台：`<base-url>/admin`，用管理员登录，进入“活动中心”，可看到两个测试活动。
2. 进入活动工作区：
   - “报名人员”查看预置报名及会员匹配情况；
   - “签到人员”查看有效签到、现场补录和撤销/重签记录；
   - “活动工具”或抽奖控制台可查看签到二维码、创建/查看抽奖工具、打开大屏；
   - 把 `<public-origin>` 对应的签到链接在手机同一局域网下打开即可测试扫码签到（二维码由前端在浏览器中使用 `qrcode` 实时绘制，内容是当前页面 origin + `public_path`）。
3. 按 [TEST_CASES.md](TEST_CASES.md) 逐项执行。建议在独立演示环境中按文档顺序执行一遍，覆盖正常签到、信息不匹配、重复签到、现场补录、无补录拒绝、撤销/重签、抽奖、幂等键、跨工具不重复中奖、撤奖后重新抽取、大屏只读等场景。
4. 重复本地演示需要干净数据时，**仅在确认是专用演示环境后**可删除数据卷重建（会清空所有业务数据和管理员会话，切勿对共享/生产数据执行）：

   ```sh
   docker compose down -v
   docker compose up -d --build
   ```

   重建后按根目录 README 重新初始化管理员，再运行本脚本。

## 安全与提交约定

- 本目录只应提交 `test-data.json`、`seed_test_data.py`、`TEST_CASES.md`、`README.md` 等脱敏内容。
- **不要提交**：`.env`、任何数据库密码或管理员密码、`deploy/tls/*.crt|*.key`、`deploy/backups/`、带有效 Token 的 `usecase/*.local.json` / `usecase/output/`、真实用户名单或真实手机号。
- 手机号 `13800000001`–`13800000003`、`13800000010`–`13800000011`、`13900000009` 均为演示用虚构号码；请勿替换为真实个人信息后提交。
- 若把本脚本用于非本地环境，请使用专用的演示/测试数据库与独立管理员账号，结束后清理演示数据。
