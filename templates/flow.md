---
topic: <flow-name>
repos:
  <alias>: <40-char-commit-sha>
watched_paths:
  - <alias>:<key-source-file-or-dir>
updated_at: YYYY-MM-DD
---

# <核心流程名称>

- **触发条件**：<事件 / 接口 / 定时任务>
- **前置开关**：<宏 / 配置键及默认值>

## 调用时序

```mermaid
sequenceDiagram
    participant Src as <发送端/入口>
    participant Dst as <消费端/处理方>
    Src->>Dst: <消息或调用>
```

## 逐跳定位表

| 跳数 | 仓库 | 关键符号 | 源码位置 | 关键动作 / 条件 |
| --- | --- | --- | --- | --- |
| 1 | `<alias>` | `<entry_fn>` | `<alias>@<sha>:<path>:<start>-<end>` | <触发条件与动作> |

## 例外分支与平台差异

- 列出失败重试、超时取消、竞态风险或不同平台/产品变体的行为差异。
