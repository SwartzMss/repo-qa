# Agent-First Wiki 规范

本 Wiki 的第一读者是**问答 Agent**（同时保持人类可读），目标是让 Agent 用最少的跳数定位事实、避开误区，并在代码演进时能低成本判断哪些知识已经过时。

## 核心原则

- **写地图，不写流水账**：不按目录树 1:1 复述每个文件夹；Agent 可以自己跑 `project_snapshot.py` 和 `repo_map.py`。只沉淀高信噪比索引：术语映射、跨模块/跨仓契约、端到端关键链路、构建覆盖关系和反直觉坑点。
- **不贴大段源码**：用 `别名@提交:路径:行号`（或行范围）配合同行反引号符号名（如 `` `pm_enter_sleep()` ``）代替粘贴源码，既节省上下文又能被 `verify_citations.py` 自动做行号漂移校验。
- **图优于散文**：核心调用链和跨仓交互优先用紧凑的 Mermaid `sequenceDiagram` 或 `flowchart` 配合逐跳引用表表达。
- **无孤儿页**：所有专题页必须能从 `00-index.md` 的相对 Markdown 链接直接或间接到达，否则会被校验器标记为 `orphan_page`。

## 目录结构（4+1 分层）与标准模板

默认放在项目下的 `.wiki/` 目录或独立 Wiki 仓库中，每类页面直接参照仓库根目录的 `templates/` 起草：

```text
.wiki/
├── 00-index.md               # 总路由表（模板: templates/00-index.md）
├── 01-architecture.md        # 架构、构建、配置覆盖与真/假实现（模板: templates/01-architecture.md）
├── flows/                    # 核心端到端调用链，每条主流程 1 页（模板: templates/flow.md）
│   └── <flow-name>.md
├── contracts/                # 跨模块/跨仓契约对照表（模板: templates/contract.md）
│   └── <contract-name>.md
└── gotchas-and-decisions.md  # 设计意图、历史修复边界与坑点（模板: templates/gotchas-and-decisions.md）
```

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
- **`watched_paths`**：本页结论强依赖的文件或目录前缀，格式为 `别名:相对路径`（目录建议以 `/` 结尾）。尽量精确列出核心相关文件，避免整仓无差别监听导致频繁误报过期。若 `.wiki/` 存放在代码仓库内部，推荐**先提交代码，再基于该代码提交 SHA 生成并单独提交 `.wiki/`**，这样纯文档提交不会触发代码 `watched_paths` 过期。

## 可选配置文件：`repo-wiki.json`

单仓项目可免配置（脚本会自动探测当前 Git 根目录）。多仓项目推荐在工作区根目录放置 `repo-wiki.json`（模板见 [templates/repo-wiki.json](../templates/repo-wiki.json)），所有脚本不传 `--manifest` 时也会自动查找该文件。
