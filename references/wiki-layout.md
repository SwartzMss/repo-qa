# Agent-First Wiki 规范

本 Wiki 的第一读者是**问答 Agent**（同时保持人类可读），目标是让 Agent 用最少的跳数定位事实、避开误区，并在代码演进时能低成本判断哪些知识已经过时。

## 核心原则

- **写地图，不写流水账**：不按目录树 1:1 复述每个文件夹；Agent 可以自己跑 `git ls-tree`。只沉淀高信噪比索引：术语映射、跨模块/跨仓契约、端到端关键链路、构建覆盖关系和反直觉坑点。
- **不贴大段源码**：用 `别名@提交:路径:行号`（或行范围）代替复制粘贴源码，避免污染上下文并导致过期误导。
- **图优于散文**：核心调用链和跨仓交互优先用紧凑的 Mermaid `sequenceDiagram` 或 `flowchart` 配合逐跳引用表表达。

## 目录结构（4+1 分层）

默认建议放在项目下的 `.wiki/` 目录或独立的 Wiki 仓库中（若目标平台仅支持单篇文档，可将总览与核心索引合成为单篇）：

```text
.wiki/
├── 00-index.md               # 总路由表（术语词典 + 仓库清单 + 问题路由，Agent 必读第一跳）
├── 01-architecture.md        # 仓库职责、构建入口、配置覆盖顺序、真实实现 vs 测试替身分界
├── flows/                    # 核心端到端调用链（每条主流程 1 页，控制总页数精简）
│   └── <flow-name>.md
├── contracts/                # 跨模块/跨仓契约（消息 ID、Topic、Proto/IDL、配置键、编译宏矩阵）
│   └── <contract-name>.md
└── gotchas-and-decisions.md  # 设计意图、历史 Bug/修复边界、废弃入口警示、待团队确认项
```

### 各文件核心内容要求

1. **`00-index.md`**
   - **项目与仓库边界**：别名、职责、基准引用与完整 `SHA`。
   - **业务术语映射表**：`业务词 / 缩写 | 代码符号 / 配置键 / 路径 | 说明`（解决自然语言与代码命名不一致的问题）。
   - **问题路由表**：`问题类型 | 先看哪个文件 | 关键锚点`。
2. **`01-architecture.md`**
   - 构建系统与入口（`CMakeLists.txt`、`Android.bp`、`package.json` 等）、多平台/多产品配置覆盖链、测试替身（Mock/Fake）所在位置。
3. **`flows/<flow-name>.md`**
   - 触发条件与前置开关 -> 精简 Mermaid 时序图/流程图 -> 逐跳定位表（`步骤 | 仓库 | 位置(别名@提交:路径:行号) | 动作/条件`）-> 异常处理与平台差异。
4. **`contracts/<contract-name>.md`**
   - 发送端、协议定义位置、消费端注册/回调、版本兼容性与默认值。
5. **`gotchas-and-decisions.md`**
   - 只写“单看当前源码容易误解”的事实：历史妥协原因、已修故障的版本边界、看着像入口但实际废弃的目录。

## 必须包含的 Frontmatter 保鲜元数据

每篇 Wiki Markdown 顶部必须带有如下 YAML Frontmatter，供 `scripts/wiki_staleness.py` 和 `scripts/verify_citations.py` 自动检查：

```yaml
---
topic: sleep-to-mqtt
repos:
  power: 8f3a1c2d4e5f60718293a4b5c6d7e8f901234567
  protocol: 2d9e4b10a1b2c3d4e5f60718293a4b5c6d7e8f90
  mqtt: 71c0a2ef0987654321fedcba0987654321fedcba
watched_paths:
  - power:src/pm/
  - protocol:idl/pm_msg.proto
  - mqtt:src/client/reconnect.c
updated_at: 2026-12-21
---
```

- **`repos`**：本页内容依据的仓库别名与**完整提交 SHA**（不要写 `main` 等可变分支名）。
- **`watched_paths`**：本页结论强依赖的文件或目录前缀，格式为 `别名:相对路径`（目录建议以 `/` 结尾）。尽量精确列出核心相关文件，避免整仓无差别监听导致频繁误报过期。

## 可选配置文件：`repo-wiki.json`

多仓项目可在工作区放置 `repo-wiki.json`，让 Agent 与 Python 脚本共享同一份仓库绑定（相对路径基于该文件所在目录解析）：

```json
{
  "wiki_dir": ".wiki",
  "repositories": [
    { "alias": "power", "root": "../power", "ref": "main", "role": "电源状态管理" },
    { "alias": "protocol", "root": "../protocol", "ref": "v2.1", "role": "跨仓消息与 IDL 定义" },
    { "alias": "mqtt", "root": "../mqtt", "ref": "release/2.x", "role": "网络重连与客户端" }
  ]
}
```
