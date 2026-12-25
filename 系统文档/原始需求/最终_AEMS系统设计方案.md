# 校友活动运营管理系统（AEMS）系统设计说明书

版本：V1.1 · 方案评审稿 · 2026-12-23

> 变更记录（V1.1）：公开签到新增设备 UUID 回访识别。首次访问生成随机 UUID 并存入 localStorage / Cookie，再次用同一手机或浏览器扫码可直接识别已签到，并展示本人签到信息与活动信息；清除缓存或换浏览器会失效，轻量化场景接受该限制，由手机号唯一约束兜底防重复。涉及 2.4、4、5、6、9、10 节。

## 1. 建设目标与范围

以会员为基础、活动为核心、工具为扩展，完成会员维护、报名、签到、抽奖闭环。面向中小型校友会，浏览器访问、手机扫码、单机 Docker 部署。一期不包含会员登录、线上支付、短信验证、投票及多租户；公开签到以设备 UUID 作回访识别，不引入账号体系。以下未明确的业务规则均为评审建议，不视为已确认需求。

## 2. 功能与权限

| 功能         | 超级管理员 | 助理管理员 | 访客 |
| ---------- | ----- | ----- | -- |
| 管理员账号维护    | 是     | 否     | 否  |
| 会员、分会、字典维护 | 是     | 是     | 否  |
| 活动、报名、签到管理 | 是     | 是     | 否  |
| 工具配置及执行抽奖  | 是     | 是     | 否  |
| 公开签到表单     | 是     | 是     | 是  |

默认唯一超级管理员由首次启动环境变量初始化，强制修改初始密码，不允许删除、停用或降级。超级管理员可创建、编辑、重置密码、启停和删除助理账号；助理不能管理其他管理员。删除采用逻辑删除，保留操作记录。所有后台接口执行服务端鉴权。

### 2.1 会员管理

列表显示姓名、手机号、性别、单位、华科就读专业、毕业年限、分会、会员类型、状态及更新时间。支持分页、姓名模糊搜索、手机号搜索、分会筛选，组合条件 AND。支持创建、编辑、删除、启用、停用。姓名、手机号、性别必填；其余选填。建议将“毕业年限”定义为四位毕业年份（待确认），不存随时间变化的年数。手机号按规范化号码唯一，默认中国大陆号码并预留国际号码。停用会员不再作为新增报名的可选会员，历史记录不变。删除为软删除，重复号码提示恢复旧记录。

分会列表支持创建、编辑；名称唯一，可选联系人、备注。会员类型字典初始化为校友、秘书长、理事、会长，支持新增、编辑、排序、启停；已引用类型不物理删除。会员类型与系统权限完全独立。默认一个会员一个分会、一种会员类型（待评审）。

### 2.2 Excel 导入

会员模板列：姓&#x540D;*、手机号*、性&#x522B;*、工作单位、华科就读专业、毕业年份、所属分会、会员类型。报名模板列：姓名*、手机号*、就读专业、毕业年份。下载 xlsx 模板，手机号列为文本；上传后先预检、展示错误行及重复行，确认后事务写入合法行；错误行可下载修正。默认不覆盖已有会员；报名重复按活动+手机号跳过。未知分会或类型报错，不自动创建。建议每批最多 5000 行、10MB，限制解压大小，拒绝宏文件；预检后提交时再次校验唯一约束。

### 2.3 活动管理

活动字段：名称、开始结束时间、地点、简介、状态、签到开放时间、签到关闭时间。状态：草稿→已发布→已结束；可取消，已取消不可签到或抽奖。发布后可生成独立签到二维码；列表显示报名数、签到数、工具数。活动结束后历史只读（必要更正由超级管理员审计执行）。

报名人员支持从启用会员选择、手动新建、Excel 导入；每个活动按手机号唯一。保存姓名、手机号、专业、毕业年份快照，以及 member_id（可空）、来源（MEMBER/NON_MEMBER）、录入方式（SELECT/MANUAL/IMPORT/WALK_IN）。手动和导入按规范化手机号匹配启用会员；姓名不一致提示核对，不能静默覆盖会员。来源表示录入时是否匹配会员，历史不随会员修改变化；非会员不自动入会。

### 2.4 签到

二维码指向 HTTPS 公网可达地址 /s/{token}，token 为高熵随机值，后台可轮换作废旧码。无需登录，移动端填写姓名、手机号、就读专业、毕业年份（均必填）。服务端校验活动状态、签到窗口、字段、频率。手机号匹配报名记录后签到；姓名不一致提示现场工作人员核对。建议允许未报名人员现场签到：在同一事务创建 WALK_IN 报名记录并签到，按会员手机号匹配来源；可配置仅允许已报名。签到信息保存独立快照，不自动修改会员档案。后台可查看签到时间、来源、撤销签到（需理由且已中奖人员不可直接撤销）。公开页面不展示人员列表或完整手机号。无短信验证意味着不能证明本人身份，二维码可被转发；一期接受该风险，现场可人工核验。

**设备 UUID 与回访识别（V1.1 新增）**：用户首次访问公开签到页时生成随机 UUID v4，由前端 crypto.randomUUID() 或后端下发，写入 localStorage（Cookie 作兜底），后续访问直接读取同一值并随公开签到请求提交。服务端在 event_checkin 保存 visitor_uuid，按 (event_id, visitor_uuid) 查询本场有效签到记录：命中时 GET /public/checkin/{token} 直接返回「已签到」状态、本人签到信息快照（姓名、脱敏手机号、就读专业、毕业年份、签到时间）与活动公开信息（名称、时间、地点、简介），前端跳过四字段表单，直接展示签到后信息页；未命中时正常展示表单。UUID 仅作设备级回访识别与加速展示，不作为身份凭证，也不作为幂等依据——提交时仍由 (event_id, 规范化手机号) 唯一报名与 registration_id UNIQUE 保证不重复写入。清除缓存、换浏览器、无痕模式或换设备会导致 UUID 失效并回落为普通签到流程，该限制在当前轻量化现场使用场景中可接受，必要时由工作人员人工核验。UUID 随机生成、不含个人信息，不用于跨活动追踪，不写入日志。

### 2.5 活动工具及抽奖

一个活动可绑定多个工具实例，工具类型注册表一期仅 LOTTERY。工具列表支持创建、配置、打开、停用。抽奖工具有独立大屏路由，管理员登录后访问；默认内置背景，支持上传 PNG/JPEG/WebP（建议 5MB），禁止 SVG/脚本，使用随机文件名。大屏显示活动名称、奖项、剩余名额、候选人数、抽奖动画和中奖姓名（手机号脱敏）。

每个工具配置多个奖项：名称、奖品描述、中奖人数、顺序。奖项状态未开始/已完成，允许分批抽取；默认同一活动所有抽奖工具之间不重复中奖（待确认）。人员池仅取当前活动有效签到记录，排除已有效中奖者；每次抽奖实时取池并保存候选数量及结果。服务端 SecureRandom 无放回随机抽取，前端动画仅展示服务端已持久化结果。人数不足时拒绝执行并提示，不自动缩减。首次抽奖后锁定已执行奖项配置；刷新页面恢复结果。撤销中奖需超级管理员、理由及审计，撤销后名额恢复；保留历史结果。使用请求幂等键、数据库写事务与唯一索引避免重复抽取。默认不提供手工指定中奖者。

## 3. 技术架构

Vue 3 + TypeScript + Element Plus；Java 21 + Spring Boot 3.x + Spring Security + MyBatis + SQLite JDBC；Apache POI 处理 Excel，ZXing 生成二维码。版本锁定为实施时仍受支持的兼容版本。前端 Vite 构建产物放入 Spring Boot static，单 JAR 提供 REST API 和 SPA；配置 SPA 路由回退但不吞掉 API 404。无需 Redis、MQ、独立数据库服务。Session 采用单实例内存会话，重启后重新登录。若后续并发写入或高可用需求增长，迁移 PostgreSQL/MySQL，保持服务层接口不变。

```mermaid
flowchart LR
 A[管理员浏览器] --> P[HTTPS 入口]
 B[手机扫码] --> P
 P --> C[Spring Boot 单体 / Vue 静态资源]
 C --> D[(SQLite)]
 C --> E[持久化上传目录]
```

## 4. 数据模型

所有主键使用 INTEGER PRIMARY KEY；时间统一 UTC 存储，界面按活动时区展示；外键启用，历史实体不级联物理删除。以下为逻辑模型，实施阶段生成迁移 SQL。

| 表                  | 核心字段及约束                                                                                                                              |
| ------------------ | ------------------------------------------------------------------------------------------------------------------------------------ |
| admin_user         | id, username UNIQUE, password_hash, role, enabled, deleted_at, created_at                                                            |
| branch             | id, name UNIQUE, contact, remark, updated_at                                                                                         |
| dict_item          | id, dict_code, item_code, label, sort_no, enabled；UNIQUE(dict_code,item_code)                                                        |
| member             | id, name, phone UNIQUE, gender, employer, major, graduation_year, branch_id FK, type_id FK, enabled, deleted_at                      |
| event              | id, name, venue, description, start_at, end_at, status, checkin_start, checkin_end, token UNIQUE, allow_walk_in, timezone            |
| event_registration | id, event_id FK, member_id FK nullable, name, phone, major, graduation_year, source, entry_method, deleted_at；UNIQUE(event_id,phone) |
| event_checkin      | id, event_id FK, registration_id FK UNIQUE, visitor_uuid, name, phone, major, graduation_year, checked_at, revoked_at, revoke_reason |
| event_tool         | id, event_id FK, tool_type, name, enabled, config_json, created_at                                                                   |
| lottery_prize      | id, tool_id FK, name, description, quota CHECK(quota>0), sort_no                                                                     |
| lottery_draw       | id, prize_id FK, request_key UNIQUE, candidate_count, draw_count, operator_id FK, created_at                                         |
| lottery_winner     | id, draw_id FK, event_id FK, prize_id FK, checkin_id FK, revoked_at, revoke_reason                                                   |
| audit_log          | id, operator_id nullable, action, target_type, target_id, detail_json, created_at                                                    |

有效中奖唯一索引：CREATE UNIQUE INDEX ux_winner_active ON lottery_winner(event_id,checkin_id) WHERE revoked_at IS NULL; 设备回访索引：CREATE UNIQUE INDEX ux_checkin_visitor ON event_checkin(event_id,visitor_uuid) WHERE visitor_uuid IS NOT NULL AND revoked_at IS NULL; 为按活动 + 设备快速识别已签到，签到表冗余 event_id，服务层仍以 registration_id UNIQUE 与 (event_id,phone) 保证幂等。服务层验证奖项、签到和活动归属一致。报名软删除后再次添加采用恢复原记录；签到撤销后重新签到更新有效状态并审计。建议为 member(branch_id,enabled)、event_registration(event_id)、event_checkin(event_id)、event_tool(event_id)、lottery_prize(tool_id)、lottery_winner(prize_id) 建索引。

```mermaid
erDiagram
 BRANCH ||--o{ MEMBER : contains
 DICT_ITEM ||--o{ MEMBER : categorizes
 EVENT ||--o{ EVENT_REGISTRATION : has
 MEMBER o|--o{ EVENT_REGISTRATION : matches
 EVENT_REGISTRATION ||--o| EVENT_CHECKIN : signs
 EVENT ||--o{ EVENT_TOOL : binds
 EVENT_TOOL ||--o{ LOTTERY_PRIZE : configures
 LOTTERY_PRIZE ||--o{ LOTTERY_DRAW : executes
 LOTTERY_DRAW ||--o{ LOTTERY_WINNER : records
 EVENT_CHECKIN ||--o{ LOTTERY_WINNER : wins
```

## 5. REST API 草案

统一 /api/v1 前缀，JSON 响应，分页 page/size，错误使用 HTTP 400/401/403/404/409/429 等及业务错误码。后台接口默认登录且 CSRF 防护；公开签到单独限流。所有 ID 均校验资源归属。

| 方法及路径                                                              | 功能                                                                 |
| ------------------------------------------------------------------ | ------------------------------------------------------------------ |
| POST /auth/login, /auth/logout                                     | 登录、退出                                                              |
| GET/POST /admins                                                   | 查询、创建管理员                                                           |
| PATCH/DELETE /admins/{id}                                          | 编辑、启停、删除                                                           |
| POST /admins/{id}/reset-password                                   | 重置密码                                                               |
| GET/POST /members                                                  | 查询、创建会员                                                            |
| PATCH/DELETE /members/{id}                                         | 编辑、启停、删除                                                           |
| GET /members/import-template                                       | 模板下载                                                               |
| POST /members/import-preview, /members/import-confirm              | 导入预检、确认                                                            |
| GET/POST /branches; PATCH /branches/{id}                           | 分会维护                                                               |
| GET/POST /dicts/{code}; PATCH /dicts/{code}/{id}                   | 字典维护                                                               |
| GET/POST /events; PATCH /events/{id}                               | 活动维护及状态变更                                                          |
| GET/POST /events/{id}/registrations                                | 报名查询及新增                                                            |
| PATCH/DELETE /events/{id}/registrations/{rid}                      | 报名维护（已签到限制删除）                                                      |
| GET /events/{id}/registrations/import-template                     | 报名模板                                                               |
| POST /events/{id}/registrations/import-preview, /import-confirm    | 报名导入（同一路径前缀）                                                       |
| GET /events/{id}/checkin-qr; POST /events/{id}/rotate-token        | 二维码及轮换                                                             |
| GET/POST /public/checkin/{token}                                   | 获取活动公开信息（携带 visitor_uuid 时返回已签到状态、本人信息与活动信息）、提交签到（写入 visitor_uuid） |
| GET /events/{id}/checkins; POST /events/{id}/checkins/{cid}/revoke | 签到查询及撤销                                                            |
| GET/POST /events/{id}/tools; PATCH /tools/{id}                     | 工具维护                                                               |
| GET/POST /tools/{id}/prizes; PATCH/DELETE /tools/{id}/prizes/{pid} | 奖项配置                                                               |
| POST /tools/{id}/background                                        | 上传背景                                                               |
| POST /tools/{id}/draw                                              | 执行抽奖（prizeId,count,requestKey）                                     |
| GET /tools/{id}/results; POST /tools/{id}/winners/{wid}/revoke     | 查询及撤销中奖                                                            |

## 6. 页面设计

后台采用左侧导航：管理员管理（仅超管）、会员管理（会员列表、分会、会员类型）、活动管理。活动详情使用概览、报名人员、签到人员、活动工具四个页签。报名/签到列表顶部显示统计和操作按钮；抽奖工具配置与大屏分离，大屏支持全屏、选择奖项、开始抽奖、展示结果。手机签到为单列四字段表单：首次访问生成并持久化设备 UUID，再次扫码命中已签到记录时跳过表单，直接展示本人签到信息与活动信息（含名称、时间、地点）；提交后显示成功或已签到，不回显完整手机号。所有删除、撤销、结束操作二次确认。

## 7. 工程结构及扩展机制

后端按 auth/admin/member/branch/dict/event/checkin/tool/lottery/common 分包，每模块 controller/service/mapper/domain；前端按 views、api、components、router、stores 划分。工具接口 ActivityToolHandler 定义 type、validateConfig、initialize、getViewRoute；Spring 注入 List<ActivityToolHandler> 后构建类型映射，重复类型启动失败。新增工具实现接口并注册前端页面，不修改活动主流程。抽奖奖项和结果采用专用关系表，不将所有业务数据塞入 JSON。

## 8. 部署及运维

示例 Compose（镜像需项目构建后提供，非现成可运行镜像）：

```yaml
services:
  aems:
    image: aems:1.0.0
    restart: unless-stopped
    ports:
      - '127.0.0.1:8080:8080'
    environment:
      AEMS_DB_PATH: /data/aems.db
      AEMS_UPLOAD_PATH: /data/uploads
      AEMS_PUBLIC_BASE_URL: ${AEMS_PUBLIC_BASE_URL:?required}
      AEMS_ADMIN_INITIAL_PASSWORD: ${AEMS_ADMIN_INITIAL_PASSWORD:?required}
    volumes:
      - aems_data:/data
volumes:
  aems_data:
```

宿主机现有 HTTPS 反向代理转发至 127.0.0.1:8080；若无代理，增加 Caddy/Nginx 容器并配置域名证书。手机必须能访问公开域名，活动前验证现场网络。容器使用非 root 用户，确保数据目录可写；初始化密码仅首次生效，部署后从环境配置移除（相应调整启动配置），不写日志或提交 Git。SQLite 使用本地磁盘、WAL、busy_timeout（建议 5 秒）、foreign_keys=ON（每连接设置）、小连接池；写事务短且串行竞争可控，抽奖使用 BEGIN IMMEDIATE 或等效事务策略。数据库迁移使用版本化 SQL。每天使用 SQLite 在线备份 API 或 VACUUM INTO 生成一致快照，连同上传目录异地备份，建议保留 30 天，定期恢复演练。不可直接复制正在写入的单个 db 文件。日志轮转、健康检查、磁盘告警。初始资源建议 2 vCPU/2GB RAM，实际容量需压测验证。

## 9. 安全与验收

密码 BCrypt/Argon2，Cookie HttpOnly/Secure/SameSite，CSRF、防暴力登录、参数化 SQL、上传内容校验；公开签到 IP/令牌限流，避免泄露会员匹配信息；后台手机号按业务需要展示，大屏脱敏。隐私告知说明用途、保留期限及联系渠道；限制导出权限并审计，不在日志记录密码、完整手机号或签到 token。活动结束后按校友会政策清理个人信息。设备 UUID 为随机浏览器标识，不作身份认证，不写入日志；公开签到仅回显本人信息与活动公开信息，UUID 失效时按手机号兜底，不产生重复签到。

| 验收场景                       | 预期                           |
| -------------------------- | ---------------------------- |
| 删除/停用超管、助理越权               | 拒绝                           |
| 重复会员手机号、非法字典、错误 Excel 行    | 可定位错误，不产生重复数据                |
| 同活动重复报名及并发签到               | 仅一条有效报名、签到                   |
| 同一手机/浏览器再次扫码；清缓存或换浏览器后再次扫码 | 前者跳过表单直接展示已签到信息；后者回落表单且不重复写入 |
| 未报名签到                      | 按活动配置允许或拒绝                   |
| 过期/轮换二维码                   | 拒绝旧码                         |
| 非签到人员、其他活动人员               | 不进入抽奖池                       |
| 并发抽奖、重复请求、刷新               | 不重复中奖，不超名额，结果可恢复             |
| 奖项人数超过候选人数                 | 拒绝并提示                        |
| 重启容器及备份恢复                  | 业务数据和背景保留                    |
| 手机扫码、桌面全屏                  | 实际设备可用                       |

建议压测目标（非实测）：100 人同时签到，5000 会员批量导入，1000 签到人员抽奖；签到 P95 小于 2 秒（不含公网延迟），无重复数据，按实测调整容量。

## 10. 实施计划与评审决策

单开发人员初估 15–22 工作日：基础工程与权限 2–3 日；会员/字典/导入 3–4 日；活动/报名/签到 4–5 日；抽奖工具 3–4 日；测试、部署及文档 3–6 日。不含需求变更及外部域名采购。

待确认：毕业年限是否指毕业年份；会员是否允许多分会、多类型；助理权限是否需要分会隔离；是否允许未报名现场签到；同活动跨工具是否禁止重复中奖；签到是否需要身份核验（当前 UUID 仅识别设备，不证明本人身份）；公网域名与 HTTPS、预计峰值人数、个人信息保留期限。当前方案采用单分会单类型、助理全局业务权限、允许现场报名、跨工具不重复中奖、无短信核验、以设备 UUID 作轻量回访识别（接受清缓存或换浏览器失效）的默认建议。
