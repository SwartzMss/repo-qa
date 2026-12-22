---
topic: <contract-name>
repos:
  <alias>: <40-char-commit-sha>
watched_paths:
  - <alias>:<idl-or-header-path>
updated_at: YYYY-MM-DD
---

# <契约 / 协议 / 配置名称>

## 契约对照表

| 标识（消息 ID / Topic / 配置键 / 宏） | 定义位置 | 生产端 / 写入方 | 消费端 / 读取方 | 默认值与约束 |
| --- | --- | --- | --- | --- |
| `<ID_OR_KEY>` | `<alias>@<sha>:<path>:<line>` | `<alias>@<sha>:<path>:<line>` | `<alias>@<sha>:<path>:<line>` | <默认值、单位、版本兼容> |

## 变更风险提示

- 列出修改该契约时必须同步更新的对端仓、序列化版本或兼容性要求。
