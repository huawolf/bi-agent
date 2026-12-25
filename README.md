# bi-agent

`bi-agent` 是一个开源、AI 原生的商业智能平台，以 Python、Next.js、SQLite 和 DuckDB 构建。底层提供数据目录、数仓物化、语义模型、指标中心、数据产品、血缘、认证和治理，上层通过 Web 分析门户与统一聊天入口提供问数、知识咨询、AI 图表、归因分析、报告和数字机器人。

项目当前版本包含公共契约、端到端查询闭环、知识检索、分析报告、看板、数据产品、机器人、数仓、血缘和后台 worker。

## 已实现能力

- 数据目录：DuckDB 数据源注册、`information_schema` 同步和版本化目录快照。
- 数仓模型：SQL transformation model、DuckDB 表物化和物化运行记录。
- 语义与指标中心：语义模型版本、指标草稿、修订冲突、不可变发布版本、派生指标依赖固定和 SQLGlot 编译。
- 统一查询链路：`QuerySpec → 语义解析 → 权限求值 → SQL 守卫 → 只读执行 → ResultSet`，每次执行记录指标版本、SQL、策略和耗时。
- 治理：资源 ACL、行级过滤、列级脱敏和开发/严格认证模式。
- 智能分析：结构化 Chat/SSE、多轮 `QuerySpec` 修订、OpenAI 兼容 LLM 规划器及确定性回退。
- 知识检索：文档切片、混合检索、指标口径答案和可追溯引用。
- 分析报告：期间对比、维度贡献、Finding 分类、证据运行 ID 和持久化报告。
- 可视化：受控 `ChartSpec`、柱/线/指标卡、保存视图、看板草稿和不可变发布版本。
- 数据产品与机器人：产品资源聚合和发布、机器人定义、手动运行、定时运行记录和 worker。
- 血缘：数据源、表、模型、指标、转换、视图、看板、产品、机器人和报告的节点与边。

## 本地启动

项目使用 Python 3.10+，依赖和 workspace 由 `uv` 管理。本地控制面使用 SQLite，分析数据和物化结果使用 DuckDB，不需要额外数据库服务。

```bash
uv sync
cp .env.example .env
make dev
```

`make dev` 使用 `bi-agent-local` 在一个终端中启动 API、worker 和 Web，自动检查前端依赖、等待服务健康，并在按下 `Ctrl-C` 后清理全部子进程。首次运行时会在 `var/` 创建 `control.db` 和 `analytics.duckdb`，并写入目录、语义模型、指标、治理策略、知识、看板、数据产品和机器人演示数据。

演示分析库是一套 2026-01-01 至 2026-12-27 的确定性合成 O2O 生鲜零售数据，共 3036 个订单、8210 条订单商品明细，并生成 `fact_order`、`dim_customer`、`dim_sku`、`dim_warehouse` 四张辅助表。数据覆盖 7 个大区、13 个城市、28 个前置仓/门店仓/中心仓、4 个渠道、8 个一级品类、24 个二级品类、72 个 SKU、705 个客户，以及会员、家庭结构、获客渠道、活动、优惠券、支付、配送时段、天气、节假日和履约状态等维度。语义模型发布 37 个指标，包括 GMV、实收金额、净收入、毛利、毛利率、客单价、优惠率、履约成本、准时率、延迟率、取消率、退款率、复购率和客诉率。

默认地址如下：

- 门户：`http://127.0.0.1:3101`
- API：`http://127.0.0.1:3102`
- Swagger：`http://127.0.0.1:3102/docs`

也可以分别启动：

```bash
make api
make worker
make web
```

演示登录账号如下：

```text
用户账号：portal@bi-agent.local
密码：bi-agent-demo
```

登录后可以执行示例问题：

- “按渠道查看上周净收入”
- “净收入口径是什么”
- “为什么上周净收入变化”
- “生成上周净收入简报”

门户还支持打开看板和报告、重新执行保存视图、运行会话内机器人并查看结构化结果。

## 门户页面

门户采用顶部主导航、浅色工作区和独立路由页面：

1. 数据大盘 `/dashboards`：默认首页，聚合已发布看板、数据产品、机器人和分析报告。
2. 我的数据 `/data`：保存的分析视图，打开时重新校验权限并执行语义查询。
3. 分析工作台 `/analysis`：查数据、问口径、AI 图表、归因分析、报告生成和结果保存。
4. 指标中心 `/metrics`：查看指标定义、计算表达式、基础指标、负责人、单位和发布版本。
5. 定制看板 `/custom-dashboards`：发布个人看板，按当前用户的数据权限展示组件。
6. 数据目录 `/catalog`：查看数据源、表字段、语义模型、维度定义和端到端血缘。

根路径 `/` 自动进入数据大盘。导航入口不再使用单页滚动锚点，后续复杂功能直接进入对应页面扩展。

端口、认证、存储路径和 worker 轮询周期可通过 `.env` 调整。`var/control.db` 和 `var/analytics.duckdb` 是持久文件，停止并重新启动服务后，用户、会话、指标版本、视图、报告、产品和机器人运行记录会保留。

## 认证配置

门户默认使用 `POST /api/v1/auth/login` 获取签名 Bearer token，并通过 `GET /api/v1/auth/me` 恢复会话。密码使用 PBKDF2-SHA256 加盐存储，token 使用 HMAC-SHA256 签名并带过期时间。

开发环境为兼容本地测试，未开启强制认证时仍接受 `X-User-Id`、`X-Role`、`X-Tenant-Id` 信任头。生产或共享环境应开启严格认证：

```bash
export BI_REQUIRE_AUTH=true
export BI_AUTH_SECRET='replace-with-a-long-random-secret'
export BI_PLATFORM_SECRET='replace-with-a-separate-platform-encryption-secret'
export BI_DEMO_PASSWORD='replace-the-demo-password'
uv run bi-agent-api
```

严格模式下除 `/health`、登录和 OpenAPI 页面外，所有 API 都要求有效 Bearer token。

## LLM 规划器

默认使用确定性规划器。配置 OpenAI 兼容接口后，模型只接收语义模型和已发布指标目录，并返回经 Pydantic、语义目录和后续编译器校验的 `QuerySpec` 或 `ComparisonRequest`。模型输出不包含可执行 SQL；调用失败、JSON 非法或引用未知指标时自动回退确定性规划器。

```bash
export BI_LLM_BASE_URL='https://model.example.com/v1'
export BI_LLM_API_KEY='...'
export BI_LLM_MODEL='your-model'
export BI_LLM_TIMEOUT_SECONDS=30
uv run bi-agent-api
```

平台管理员也可以在门户右上角的“模型与平台设置”中保存 Endpoint、模型和 API Key。平台配置优先于上述环境变量，API Key 加密后写入控制面，接口只返回是否已配置和末位提示。

## 后台 worker

worker 与 API 共享组合根，按机器人定义中的 `interval_minutes` 执行到期任务：

```bash
uv run bi-agent-worker --once
uv run bi-agent-worker --poll-seconds 60
```

也可以用管理员 token 调用 `POST /api/v1/robots/run-due` 触发同一调度逻辑。

## 开发检查

```bash
uv run ruff format .
uv run ruff check .
uv run pytest -q
uv run mypy .

cd apps/web
npm run lint
npm run build
```

## 主要目录

- `packages/bi-contracts`：公共 DTO、认证会话、QuerySpec、消息块、治理和分析契约
- `packages/bi-platform`：本地用户、密码哈希、token 登录和身份上下文
- `packages/bi-catalog`：数据源、目录快照、转换模型和数仓物化
- `packages/bi-semantic`：语义模型、指标版本和 SQLGlot 编译器
- `packages/bi-query`：SQL 守卫、DuckDB 执行、审计和结果存储
- `packages/bi-governance`：资源 ACL、行策略和脱敏
- `packages/bi-lineage`：资产血缘节点、边和邻域查询
- `packages/bi-knowledge`：知识文档、混合检索和引用
- `packages/bi-analysis`：期间对比、贡献归因和报告
- `packages/bi-visual`：ChartSpec、保存视图和看板
- `packages/bi-agent`：Chat、SSE、规划器和机器人执行适配
- `packages/bi-products`：数据产品和机器人生命周期
- `apps/api`：FastAPI 组合入口
- `apps/worker`：后台任务入口
- `apps/web`：Next.js 分析门户

## 文档与贡献

- [文档入口](docs/README.md)：公开文档导航
- [总体设计方案](docs/design/overall-design.md)：产品定位、架构边界、查询协议、模块职责和演进路线
- [贡献指南](CONTRIBUTING.md)：开发环境、质量检查、文档要求和提交方式
- [安全策略](SECURITY.md)：漏洞报告方式和安全范围

欢迎通过 Issue 和 Pull Request 参与改进。提交代码前请运行 `make check` 和前端检查，涉及公开行为、契约或架构边界的变更需要同步更新设计文档与测试。

## 许可证

本项目采用 [MIT License](LICENSE)。
