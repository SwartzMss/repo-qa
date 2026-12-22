---
topic: architecture
repos:
  <alias>: <40-char-commit-sha>
watched_paths:
  - <alias>:<build-file>
updated_at: YYYY-MM-DD
---

# 架构、构建与配置覆盖

## 模块拓扑

```mermaid
flowchart LR
    A["模块 A"] --> B["模块 B"]
```

## 构建目标与平台分流

| 仓库 | 构建文件 | 关键目标 / 宏开关 | 实际生效实现 |
| --- | --- | --- | --- |
| `<alias>` | `<alias>@<sha>:<path>:<line>` | `<TARGET_OR_MACRO>` | `<alias>:<src-dir>` |

## 配置覆盖顺序

从低优先级到高优先级列出配置来源（如 `默认值 -> 平台配置 -> 产品覆盖 -> 运行时参数`），并标注对应解析代码位置。

## 真实实现 vs 测试替身

- **生产代码**：`<alias>:<path>`
- **测试替身 / Mock / 废弃入口**：`<alias>:<path>`（说明切勿误判为运行路径）
