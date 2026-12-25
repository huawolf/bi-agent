# bi-agent 总体设计方案

## 1. 产品定位

`bi-agent` 是面向企业数据分析场景的 AI 原生 BI 平台。平台底层提供相对完整的传统 BI 能力，上层通过 Web 分析门户和统一对话入口提供智能分析能力。

底层能力包括数据仓库与数据集建模、语义模型、指标中心、数据产品、数据血缘、权限与审计。

上层能力包括查数据与问数据、咨询业务数据知识、AI 出表与出图、归因分析与分析报告、数字应用机器人。

项目以 Python 实现，工程由 `uv` 管理，Web 门户使用 Next.js。语义建模覆盖数据模型、语义模型、指标、维度、关系、连接路径、时间粒度和查询重写，并与查询执行、权限治理、审计和业务知识相结合。

## 2. 核心设计原则

### 2.1 所有取数走统一语义链路

聊天、指标目录、图表、看板、分析报告和数字机器人都通过同一条查询链路：

```text
QuerySpec
  → 语义模型与指标解析
  → 权限和行列策略求值
  → SQLGlot AST 编译
  → 只读执行与资源限制
  → ResultSet
  → 表格、图表、归因或报告
```

自然语言负责把问题整理成结构化 `QuerySpec`。SQL 由语义查询引擎编译产生，默认工具集中不开放任意 SQL 执行能力。

### 2.2 业务规则由确定性代码执行

LLM 负责意图理解、工具选择、澄清、知识归纳和自然语言表达。SQL 编译和数据库方言转换、指标公式和维度展开、权限和行列安全、查询资源限制、图表规范、数值计算、数据版本和审计记录由确定性代码负责。

### 2.3 权威状态归属明确

- 语义模块拥有指标和语义查询定义。
- 查询模块拥有执行结果和查询证据。
- Agent 模块拥有会话上下文和推理过程，不保存权威业务状态。
- 门户、企业 IM 和外部 API 都是同一组领域能力的不同客户端。

### 2.4 一期采用模块化单体

后端先保持一个 FastAPI 应用进程和一个任务进程，领域代码按包隔离。模块之间只通过公开接口和 DTO 通信，后续需要拆分服务时保持外部协议稳定。

## 3. 分期范围

### 3.1 一期交互形态

```text
用户 → 登录分析门户（Web）
        └─ 顶部导航与独立路由页面
              ├─ 数据大盘 /dashboards（默认首页）：看板、产品、机器人和报告
              ├─ 定制看板 /custom-dashboards：个人发布与有权限的共享看板
              ├─ 我的数据 /data：保存视图与重新执行
              ├─ 分析工作台 /analysis：智能问数、知识、图表、归因和简报
              ├─ 指标中心 /metrics：指标定义、公式、依赖和版本
              └─ 数据目录 /catalog：数据源、表结构、语义模型和血缘
```

一期以 Web 分析门户为主交互。五个基础主导航入口和定制看板使用独立路由和独立页面，门户整体采用顶部主导航、浅色工作区、蓝色主操作和卡片式信息层级。分析工作台内的固定聊天区域调用统一 Chat API，后端继续调用 Agent 和语义查询能力。数字应用机器人、企业微信、飞书、深度报告和完整数据产品运营放到后续阶段，但 Chat API 契约在一期确定。

### 3.2 P1 范围

- 登录、租户、用户、基础角色和资源级权限
- 数据源接入与数据目录同步
- 语义模型和指标中心的最小完整闭环
- 指标草稿、发布、不可变版本和版本引用
- 结构化语义查询、SQL 编译、只读执行和查询审计
- Web 门户框架、五页主导航和固定智能分析窗口
- 会话历史与结构化流式消息
- 数据表、柱状图、折线图、饼图和指标卡
- 指标口径、术语和数据字典知识检索
- 简单期间对比、维度贡献和下钻
- 保存视图、固定到工作台和导出
- 行级过滤、列级可见性和基础脱敏

一期重点打通下面的验收链路：

```text
查询上周净收入
  → 按渠道拆成图表
  → 只看华东
  → 查询指标口径来源
  → 保存图表到工作台
```

该链路必须同时经过语义层、查询引擎、权限、Agent、知识库、图表和审计。

### 3.3 P2 范围

- 数据转换模型、SQL 物化、调度和刷新状态
- 表、字段、模型、指标、图表和报告血缘
- 看板编辑、共享和版本
- 数据产品生命周期、资源组合、负责人和访问策略
- 比率指标分解、异常发现、多步归因和分析报告
- 门户内定时数字机器人、运行记录和结果推送
- 文档管理与混合检索
- 完整权限审批和脱敏策略

### 3.4 P3 范围

- 企业微信、飞书、邮件等机器人渠道
- 可供外部系统消费的数据集 API
- ClickHouse、Doris、StarRocks 等 OLAP 适配
- 查询加速和物化路由
- 指标变更影响分析、订阅和批量评估
- 多组织、多业务域和跨域查询治理

## 4. 工程基线

`bi-agent` 从公共契约和领域边界向外构建：

1. 应用程序代码位于 `apps/`，领域能力位于 `packages/bi_*`，共享依赖保持在 workspace 内。
2. 所有取数能力以结构化 `QuerySpec`、语义 SQL 编译器和统一查询接口为协议基础。
3. 权限、安全过滤、数值计算、版本记录和审计由确定性模块完成。
4. 会话和文件产物保存稳定引用及受控定义，避免复制数据库连接信息或模型生成的任意执行内容。
5. 本地运行使用 SQLite 控制面和 DuckDB 分析存储，领域模块通过适配器和 Port 隔离具体基础设施。

## 5. 总体架构

```mermaid
flowchart TB
    UI["Web 分析门户"] --> API["FastAPI 应用入口"]

    API --> AGENT["Agent Runtime"]
    API --> DOMAIN["BI 领域服务"]
    API --> PRODUCT["数据产品与机器人"]

    AGENT --> SEM["语义模型与指标中心"]
    AGENT --> KNOW["业务知识"]
    AGENT --> ANALYSIS["分析与报告"]
    AGENT --> VISUAL["图表与看板"]
    AGENT --> PRODUCT

    DOMAIN --> CATALOG["数据目录与数仓模型"]
    DOMAIN --> SEM
    DOMAIN --> VISUAL
    DOMAIN --> GOV["权限、审计与血缘"]
    DOMAIN --> PRODUCT

    SEM --> QUERY["查询引擎"]
    QUERY --> GOV
    QUERY --> EXEC["数据库与数仓适配器"]
    ANALYSIS --> QUERY
    KNOW --> INDEX["检索索引"]

    EXEC --> SOURCE[("业务库 / 数仓 / DuckDB")]
    API --> META[("SQLite 控制面")]
    PRODUCT --> WORKER["后台任务进程"]
```

本地和单机验收统一使用 `api`、`web` 和 `worker` 三个进程。SQLite 保存租户、用户、目录、语义模型、指标、会话、权限、任务和审计，DuckDB 保存演示分析数据与物化结果，知识索引和运行文件保存在本地目录。控制面和业务分析存储相互隔离，数据访问通过 SQLAlchemy 与 DuckDB 适配器封装，后续扩展 PostgreSQL、pgvector 或对象存储时不改变领域接口。

## 6. BI 领域对象

| 领域 | 核心对象 | 关键约束 |
|---|---|---|
| 数据目录 | DataSource、CatalogSnapshot、Table、Column | 保存真实结构、数据类型、主外键、更新时间和采集来源 |
| 数仓模型 | TransformationModel、Materialization、Dataset | 定义 SQL、输入数据集、输出数据集和调度策略 |
| 语义模型 | SemanticModel、Entity、Dimension、Relation、JoinPath | 每个版本保存粒度、主键、时间基准、时区和口径 |
| 指标中心 | Metric、MetricVersion、Owner、Review | 已发布版本不可修改，查询记录实际使用的版本 |
| 查询 | QuerySpec、CompiledQuery、QueryRun、ResultSet | 保存指标版本、权限决策、SQL 摘要、行数和耗时 |
| 可视化 | Chart、Dashboard、SavedView | 图表保存语义查询和视觉编码，读取时重新校验权限 |
| 业务知识 | Document、Chunk、Citation | 文档关联来源、版本、领域和访问范围 |
| 分析报告 | AnalysisRun、Finding、Evidence、Report | 计算结果与 AI 叙述分离存储 |
| 血缘 | LineageNode、LineageEdge、Evidence | 区分声明、SQL 解析、运行观测和推断关系 |
| 数据产品 | DataProduct、ProductVersion、AccessPolicy | 聚合模型、指标、看板、报告、接口和机器人 |
| 数字机器人 | RobotSpec、Trigger、Run、Delivery | 绑定工具、资源、身份、渠道和审批规则 |

## 7. 指标中心

指标定义至少包含稳定标识、名称、同义词、业务解释、负责人、所属领域、原子或派生类型、基础指标引用、计算公式、聚合方式、统计粒度、过滤条件、空值规则、精度、时间字段、时间基准、日历规则、展示时区、单位、币种、换算规则、数据质量提示、物理字段、上游模型、指标依赖和版本差异。

生命周期为 `draft → reviewed → published → deprecated`。草稿修改不改变已发布版本，查询计划记录指标 ID 和精确版本，显式请求不存在的版本时返回错误而不回退到最新版本，相同指标的新旧版本可以并列比较。指标变更需要列出受影响的语义模型、图表、报告、产品和机器人。

用户问题中的相对时间先解析成绝对半开区间，并保存业务时区。

## 8. 查询协议

### 8.1 QuerySpec

```python
class QuerySpec(BaseModel):
    model_ids: list[ModelRef]
    metrics: list[VersionedRef]
    dimensions: list[DimensionSelection]
    filters: list[FilterExpr]
    time_range: TimeRange | None
    order_by: list[OrderTerm]
    limit: int = 1000
    parameters: dict[str, JsonValue] = {}
```

### 8.2 CompiledQuery

```text
CompiledQuery
  dialect
  sql_ast
  sql
  parameters
  applied_metric_versions
  applied_policies
  warnings
```

### 8.3 ResultSet

```text
ResultSet
  query_run_id
  columns
  rows
  total_rows
  truncated
  metric_versions
  time_range
  source_snapshot
  execution_time_ms
  warnings
```

大结果保存到对象存储或使用分页引用。会话消息保存 `query_run_id`，避免重复复制整份明细数据。

## 9. 智能能力实现

### 9.1 查数据、问数据

Agent 按“理解问题和上下文、选择授权数据集、检索并绑定指标和维度、生成或修订 QuerySpec、调用语义查询服务、基于结果生成文字和图表”的流程工作。多轮追问保存当前 QuerySpec 和当前 artifact，使“按渠道拆一下”“只看上周”“换成环比”直接修订结构化条件。

### 9.2 业务数据知识

知识库收录指标说明、数据字典、术语、业务规则、分析模板和历史报告。检索使用关键词与向量混合召回，并按用户权限、业务领域和版本过滤。回答返回来源引用。同一问题同时命中知识文档与已发布指标定义时，以指标定义作为口径依据，文档冲突需要明确提示。

### 9.3 AI 图表

Agent 输出比较、趋势、占比、分布、相关或明细等图表意图，可视化模块根据数据形态生成受控的 `ChartSpec`。`ChartSpec` 描述数据引用、图形类型、坐标轴、颜色、分组、排序、格式化和交互。前端根据 ChartSpec 渲染图表，不直接保存模型生成的完整 ECharts 配置。

### 9.4 归因分析和分析报告

浅分析先确定目标指标、比较期、基准期和统计粒度，再按维度计算贡献值、贡献占比、变化率和排序，对可加指标进行贡献分解，对比率指标结合分子、分母和粒度变化展开，识别异常维度成员并继续下钻，从知识库检索可能解释并标记为待验证假设，最后生成包含发现、证据、计算过程和局限性的报告。

每个 `Finding` 引用查询结果或知识来源，并标记为观测、计算结果、待验证假设或结论。LLM 负责组织文字，数值和贡献度由分析模块计算。

### 9.5 数字应用机器人

数字机器人复用 Agent、工具、会话和权限接口。机器人定义包括角色说明、允许使用的资源和工具、输入表单、触发方式、运行身份、输出模板和交付渠道。一期确定机器人运行所需的公共 API 和契约，二期提供门户内定时执行、运行历史和结果推送，三期增加企业微信、飞书和邮件渠道。

## 10. 模块划分

目标是让模块可以由不同的 LLM 或开发人员并行实现。每个模块只通过公开接口导入，不直接访问其他模块的内部模型和表。

```text
apps/
  api/                  FastAPI 组合入口
  worker/               后台任务、物化、机器人和报告
  web/                  Next.js 门户

packages/
  bi_contracts/         公共 DTO、ID、错误、QuerySpec、消息块、Port
  bi_platform/          租户、用户、认证、审计、任务和文件基础设施
  bi_catalog/           数据源、目录同步、数仓转换模型、物化
  bi_semantic/          语义模型、指标中心、QuerySpec 绑定和 SQL 编译
  bi_governance/        资源权限和行列策略
  bi_lineage/           资产血缘、影响分析和邻域遍历
  bi_query/             查询守卫、数据库适配器、缓存和结果存储
  bi_visual/            ChartSpec、看板、保存视图和导出
  bi_knowledge/         文档入库、索引、混合检索和引用
  bi_analysis/          对比、贡献拆解、异常、下钻和分析报告
  bi_agent/             会话状态、意图规划、工具注册、模型网关
  bi_products/          数据产品、机器人定义、触发与交付
```

| 模块 | 负责内容 | 依赖方向 |
|---|---|---|
| `bi_contracts` | 稳定输入输出协议、领域 ID、错误码和流事件 | 无业务实现 |
| `bi_platform` | 认证、租户上下文、基础 RBAC、审计、文件和任务抽象 | 基础设施适配器 |
| `bi_catalog` | 数据源连接、元数据同步、转换模型、数据集和物化 | `bi_platform`、`bi_contracts` |
| `bi_semantic` | 模型版本、指标版本、维度、时间规则、连接路径和查询编译 | `bi_catalog` 公开 Port |
| `bi_query` | 方言适配、资源守卫、只读执行、结果存储和查询追踪 | `bi_contracts` |
| `bi_governance` | ACL、行级策略、列级策略和权限决策 | 资源公开 Port |
| `bi_lineage` | 血缘节点、关系、运行证据和影响遍历 | 资源公开 Port |
| `bi_visual` | 图表选择、ChartSpec、看板、保存视图和导出 | 查询结果引用 |
| `bi_knowledge` | 文档管理、切片、索引、检索、引用和冲突检测 | `bi_platform` |
| `bi_analysis` | 对比、贡献、下钻、Finding 和报告结构 | 查询和知识公开 Port |
| `bi_agent` | 会话、上下文、规划、工具调用、模型调用和流式输出 | 能力 Facade |
| `bi_products` | 产品发布、机器人、调度、运行记录和交付渠道 | Agent 和内容模块 |

## 11. 聊天与流式协议

聊天响应由 `text`、`table`、`chart`、`metric_card`、`sources`、`analysis`、`clarify`、`action`、`artifact_ref` 和 `error` 等结构化块组成。流式响应使用 SSE，事件包括：

```text
turn.started
block.started
block.delta
block.completed
action.requested
turn.completed
turn.failed
```

每个块包含稳定 `block_id` 和 `schema_version`。

## 12. 技术与运行方案

| 层次 | 当前本地运行方案 |
|---|---|
| Python 工程 | `uv workspace`，Python 3.10+ |
| API | FastAPI、Pydantic v2、SSE |
| 元数据持久化 | SQLite、SQLAlchemy 2，保留 PostgreSQL 扩展点 |
| 语义 SQL | SQLGlot AST、方言转换和结构校验 |
| 分析存储 | DuckDB 文件和物化表 |
| 检索 | 本地 hash embedding 与关键词混合检索，保留 pgvector 适配器 |
| 后台任务 | 独立 worker、SQLite 运行记录和轮询调度 |
| 文件与导出 | 本地 `var/`、`uploads/` 目录，保留对象存储适配器 |
| Web | Next.js、TypeScript、受控 `ChartSpec` 渲染 |
| 模型接入 | Model Gateway，支持 OpenAI 兼容接口和本地模型 |
| 本地编排 | `bi-agent-local` 统一启动 API、worker 和 Web，执行健康检查并管理子进程 |
| 可观测性 | `query_run_id`、机器人运行 ID、查询 SQL、策略、耗时和知识引用 |

## 13. 安全与治理

- 租户标识是核心领域字段。
- 用户权限同时包含资源级权限、行级策略和列级策略。
- 权限由查询编译和执行层强制加入。
- Agent 只能看到调用者有权访问的数据集、指标和字段。
- 业务数据库使用只读账号。
- SQL 解析拒绝多语句和非只读操作。
- 查询设置超时、最大行数、扫描量和并发限制。
- 完整审计记录使用者、问题、QuerySpec、指标版本、SQL 摘要、策略决策、行数和耗时。
- 密钥和数据库凭据不进入提示词。

## 14. 实施顺序

1. 固定 `QuerySpec`、`CompiledQuery`、`ResultSet`、消息块、流事件和模块 Port。
2. 在固定电商数据集上打通数据源、目录同步、语义模型、指标发布、QuerySpec、SQL 编译与执行、表格、Chat 流式消息、图表和保存到工作台的纵向链路。
3. 纵向链路稳定后，分别扩展知识检索、浅分析、看板、数据产品、机器人、数仓模型和血缘。

每个模块的开发任务至少包含模块目录和公开接口、领域模型及业务流程、持久化和外部适配器、针对公开接口的测试、小型固定数据集验收用例，以及通过 Port 注入的其他模块依赖。

## 15. 当前实施进度

### 已完成

- 第 1 步公共契约已经固定。
- 第 2 步纵向闭环已经完成，包含数据源注册与目录同步、语义模型与指标发布、`QuerySpec` 编译、DuckDB 执行、结果表、图表、结构化 Chat/SSE、工作台保存、查询审计和最小 Next.js 门户。
- 第 3 步已经完成本轮计划范围：知识检索、浅分析、归因报告、看板、数据产品、数字机器人、数仓物化、血缘和后台 worker。
- 演示数据集为 DuckDB `commerce` 的合成 O2O 生鲜零售订单商品明细，共 3036 个订单和 8210 条明细，并生成 `fact_order`、`dim_customer`、`dim_sku`、`dim_warehouse` 四张辅助表。数据覆盖 7 个大区、13 个城市、28 个履约仓、4 个渠道、8 个一级品类、24 个二级品类、72 个 SKU、705 个客户，以及会员、家庭结构、获客、活动、优惠券、支付、配送时段、天气、节假日和履约状态；语义模型包含 GMV、收入、成本、毛利、优惠、履约、复购和客诉等 37 个已发布指标。
- 语义与查询：语义模型和指标不可变版本、派生指标依赖固定、SQLGlot 编译、AST 守卫、DuckDB 只读执行、结果截断和完整 `QueryRun` 审计。
- 数据目录与数仓：DuckDB 数据源注册、版本化目录快照、SQL transformation model、物化运行及运行记录。
- 安全与治理：PBKDF2-SHA256 密码存储、HMAC-SHA256 短期 Bearer token、租户和用户 Principal、资源 ACL、`allow / deny / mask`、行级过滤、列级脱敏和查询策略记录。门户提供登录页；开发模式保留信任 Header，`BI_REQUIRE_AUTH=true` 时业务 API 强制认证。
- Agent 与分析：结构化消息块、SSE、多轮 `QuerySpec` 修订、OpenAI 兼容结构化规划器及确定性回退、知识混合检索与引用、期间对比、维度贡献、Finding 证据和可持久化报告。
- 可视化与产品：受控 `ChartSpec`、保存视图、看板草稿与发布版本、数据产品版本、机器人定义/运行/运行记录和门户运行入口。
- 血缘与后台任务：资产生成时写入血缘，支持声明边、运行时边和 BFS 邻域查询；worker 复用 API 组合根执行到期机器人。
- 本地运行基础设施：SQLite 保存控制面状态，DuckDB 保存分析数据和物化结果；`make dev` 启动 API、worker 和 Web，等待健康检查并统一清理进程，写入 `var/` 的数据在重启后保留。
- 示例确定性规划器支持收入、GMV、毛利、客单价、优惠、履约、复购、客诉等指标，以及渠道、城市、仓库、品类、SKU、客户、活动和天气等维度。
- 自动化验证覆盖公共契约、SQL 编译与守卫、治理、知识、分析、可视化、产品与机器人、目录物化、血缘、认证、LLM 规划器回退、worker 组合根、API Chat/SSE 和 Next.js 类型/生产构建。

### 后续演进范围

- 企业微信、飞书、邮件等外部交付渠道和外部数据集 API。
- PostgreSQL/pgvector、对象存储和多副本 worker 的可选部署扩展。
- ClickHouse、Doris、StarRocks 等 OLAP 适配、查询缓存和物化路由。
- 完整看板设计器、指标审批运营后台、复杂比率指标归因和指标变更影响批量评估。

## 16. 权限、指标设计、平台设置与定制看板

### 16.1 数据授权

平台角色负责管理职能，数据访问由“用户或用户组 → 指标、维度、语义模型”的授权决定。能力分为 `discover`、`use`、`manage`。个人授权适用于临时例外，长期授权优先授予用户组。授权可以设置到期时间，显式拒绝优先于允许，旧角色策略保留为兼容来源。

查询服务在编译前把 `QuerySpec` 转换为资源需求并批量校验。看板清单同样先汇总全部组件的去重资源，再一次完成授权计算。前端只消费服务端返回的组件状态，实际查询执行时仍由查询服务重新校验。

### 16.2 指标与维度设计

指标定义增加展示别名、英文名、同义词、口径说明、审批人、业务线、标签、等级、精度、空值规则、可加性以及维度兼容范围。发布版本继续不可变，派生指标继续固定基础指标版本。

维度支持稳定 `dimension_id`，未显式设置时使用维度名兼容已有模型。语义编译器在执行前拒绝指标声明禁止的维度组合，语义目录同时校验兼容配置引用的维度真实存在。

### 16.3 平台设置

平台管理员通过管理中心配置 OpenAI 兼容模型 Endpoint、模型名、超时和 API Key。API Key 使用认证加密写入控制面，读取接口只返回是否已配置和末位提示，加密主密钥可由 `BI_PLATFORM_SECRET` 独立配置。配置修改后，问数规划器在下一次请求自动读取新连接，校验失败仍回退确定性规划器。

### 16.4 定制看板

定制看板使用独立路由 `/custom-dashboards`。每个用户都可以创建并发布自己的看板，发布版本保存所有者、文件夹、可见范围和受众。可见范围包括私有、指定用户或用户组、租户广场。

看板受众和数据权限分别判断。明确指定的用户可以看到看板及其中的锁定组件，只有拥有组件所需全部指标和显式维度 `use` 权限的组件才会返回查询定义并执行。租户广场仅向至少有一个可执行组件的用户展示看板。分享看板不会转授指标权限，执行身份始终是当前查看者。
