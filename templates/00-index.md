---
topic: index
repos:
  <alias>: <40-char-commit-sha>
watched_paths:
  - <alias>:README.md
updated_at: YYYY-MM-DD
---

# <项目名> 项目导航

一句话说明项目目标、运行平台与边界。

## 仓库清单与基准版本

| 别名 | 职责 | 默认引用 | 基准提交 SHA | 核心入口 |
| --- | --- | --- | --- | --- |
| `<alias>` | <一句话职责> | `<ref>` | `<full-sha>` | `<alias>@<sha>:<path>:<line>` |

## 业务术语 -> 代码映射

| 业务术语 / 缩写 | 代码符号 / 配置键 / 消息 ID | 位置线索 | 说明 |
| --- | --- | --- | --- |
| <术语> | `<symbol_or_key>` | `<alias>:<path>` | <与日常叫法的对应关系> |

## 问题路由表

| 问题类型 | 先看页面 | 关注锚点 |
| --- | --- | --- |
| 架构、构建目标、配置覆盖、真/假实现 | [架构与构建](01-architecture.md) | 构建入口、产品宏、Mock 目录 |
| <核心业务流> | [<流程名>](flows/<flow-name>.md) | `<entry_symbol>` |
| <跨模块/跨仓契约> | [<契约名>](contracts/<contract-name>.md) | `<message_or_key>` |
| 设计原因、历史大坑、待确认项 | [决策与坑点](gotchas-and-decisions.md) | 历史修复、废弃目录 |
