---
topic: gotchas-and-decisions
repos:
  <alias>: <40-char-commit-sha>
watched_paths:
  - <alias>:<key-file>
updated_at: YYYY-MM-DD
---

# 设计决策、历史坑点与待确认项

## 已确认设计意图

- **<主题>**：<结论>（来源：<文档/Issue/提交 SHA>，对应代码 `<alias>@<sha>:<path>:<line>`）。

## 反直觉坑点与废弃入口

- **<坑点>**：<为什么容易看错 + 真实生效位置 `<alias>@<sha>:<path>:<line>`>。

## 历史关键修复边界

| 问题 / Issue | 修复提交 | 核对版本结果 | 备注 |
| --- | --- | --- | --- |
| `<ISSUE_OR_BUG>` | `<alias>@<fix-sha>` | 已包含 / 未合入 | <回退或移植记录> |

## 待团队确认

- 列出单靠源码无法确认的业务意图、跨仓配套版本或文档冲突。
