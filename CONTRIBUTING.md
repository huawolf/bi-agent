# 贡献指南

感谢你关注并参与 `bi-agent`。无论是缺陷报告、文档修订、测试补充还是功能实现，都有助于项目持续改进。

## 开始之前

参与项目前请阅读以下文档：

- [README](README.md)：项目能力、启动方式和基本配置
- [总体设计方案](docs/design/overall-design.md)：产品边界、查询协议和模块职责

涉及较大范围产品设计、公开契约或跨模块依赖的改动，建议先创建 Issue 说明使用场景、方案和影响范围，再提交实现。

## 开发环境

项目需要 Python 3.10+、[uv](https://docs.astral.sh/uv/) 和 Node.js 20.9+。首次准备环境时执行：

```bash
uv sync
npm --prefix apps/web install
cp .env.example .env
make dev
```

本地门户默认运行在 `http://127.0.0.1:3101`，API 运行在 `http://127.0.0.1:3102`。运行数据写入 `var/`，该目录不会进入版本控制。

## 质量检查

提交变更前至少运行后端检查和前端检查：

```bash
make check
npm --prefix apps/web run lint
npm --prefix apps/web run build
```

`make check` 会执行 Ruff 格式检查、 Ruff 静态检查、pytest 和 mypy。只修改单个模块时可以先运行对应测试，但合并前仍需通过完整检查。

## 代码与文档要求

- 新功能进入职责对应的 `packages/bi_*`、`apps/api`、`apps/worker` 或 `apps/web`，不跨模块访问内部实现或数据表。
- 所有取数继续经过 `QuerySpec → 语义解析 → 权限求值 → SQL 编译 → 执行 → ResultSet` 链路。
- 公开契约变化需要补充契约测试，并更新对应设计文档。
- 安全过滤、权限、数值计算、版本记录和执行限制由确定性代码完成，不放进提示词。
- 用户可见行为变化需要说明验证方式，并避免在示例和日志中写入真实凭据或业务数据。

## 提交 Pull Request

Pull Request 应保持主题明确，并说明：

1. 变更背景和要解决的问题。
2. 实现方式及对公开接口、数据结构或架构边界的影响。
3. 已运行的检查和测试结果。
4. 如有必要，附上界面截图或接口示例。

请避免在一个 Pull Request 中混入无关格式化和重构，以便审查者理解和验证改动。

## 报告问题

创建 Issue 时请提供清晰的复现步骤、期望结果、实际结果、运行环境和最小示例。安全漏洞不要通过公开 Issue 报告，请按照[安全策略](SECURITY.md)中的方式提交。
