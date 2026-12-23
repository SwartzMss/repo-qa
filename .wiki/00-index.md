---
topic: index
repos:
  repo-qa: 0a33d7d1fa809549c44b52ddba127a887427b715
watched_paths:
  - repo-qa:SKILL.md
  - repo-qa:README.md
  - repo-qa:scripts/
updated_at: 2026-12-23
---

# repo-qa 项目导航

`repo-qa` 是面向问答 Agent 的通用 Skill 与零外部依赖 Python 3.10+ 工具链，用于为单仓与多仓库项目构建可校验、可增量保鲜的 Agent-First Wiki，并可通过本地只读 MCP Server 暴露给任意支持 MCP 的客户端。

## 仓库清单与基准版本

| 别名 | 职责 | 默认引用 | 基准提交 SHA | 核心入口 |
| --- | --- | --- | --- | --- |
| `repo-qa` | Agent Wiki 规范、只读取证/符号图/校验脚本与 stdio MCP Server | `main` | `0a33d7d1fa809549c44b52ddba127a887427b715` | `repo-qa@0a33d7d1fa809549c44b52ddba127a887427b715:SKILL.md:1-15` |

## 业务术语 -> 代码映射

| 业务术语 / 缩写 | 代码符号 / 关键文件 | 位置线索 | 说明 |
| --- | --- | --- | --- |
| 只读安全 Git 封装 | `SAFE_GIT_ENV` / `run_git()` | `repo-qa@0a33d7d1fa809549c44b52ddba127a887427b715:scripts/git_common.py:13-33` | 强制 `core.quotepath=false`、`--no-replace-objects`、禁外连/懒拉取/写锁 |
| 仓库自动探测与清单合并 | `load_repo_specs()` | `repo-qa@0a33d7d1fa809549c44b52ddba127a887427b715:scripts/git_common.py:167-230` | 优先级 `--repo`/`--manifest` -> `repo-wiki.json` -> 单仓根目录 |
| Frontmatter 保鲜头解析 | `parse_frontmatter()` | `repo-qa@0a33d7d1fa809549c44b52ddba127a887427b715:scripts/git_common.py:279-358` | 零依赖解析 `repos` 与 `watched_paths` |
| Aider 风格符号图与骨架排序 | `_compute_pagerank()` / `_definition_priority()` | `repo-qa@0a33d7d1fa809549c44b52ddba127a887427b715:scripts/repo_map.py:621-705` | 纯 Python Personalized PageRank + 公开类型/API 优先的骨架筛选 |
| SQLite OID 解析缓存 | `_BlobParseCache` | `repo-qa@0a33d7d1fa809549c44b52ddba127a887427b715:scripts/repo_map.py:219-299` | WAL 模式按不可变 Git blob OID 缓存解析结果，跳过未改动文件 |
| 过期检测 | `evaluate_wiki_staleness()` | `repo-qa@0a33d7d1fa809549c44b52ddba127a887427b715:scripts/wiki_staleness.py:194-221` | 基于 `git diff --name-only` 对比 `watched_paths` |
| 严格门禁校验 | `verify_markdown_file()` / `_find_orphan_pages()` | `repo-qa@0a33d7d1fa809549c44b52ddba127a887427b715:scripts/verify_citations.py:394-595` | 检查引用行号、行号漂移（含表格逐格）、相对链接、孤儿页与 Mermaid |
| 本地只读 MCP Server | `RepoQaMcpServer` | `repo-qa@0a33d7d1fa809549c44b52ddba127a887427b715:scripts/mcp_server.py:114-398` | JSON-RPC 2.0 over stdio，暴露 6 个只读工具 |

## 问题路由表

| 问题类型 | 先看页面 | 关注锚点 |
| --- | --- | --- |
| 模块依赖拓扑、运行环境、测试与 CI 门禁 | [架构与模块拓扑](01-architecture.md) | `scripts/git_common.py`、`.github/workflows/wiki-check.yml` |
| 建档、问答、增量同步与门禁校验端到端流程 | [Wiki 生命周期与问答链路](flows/wiki-lifecycle.md) | `index_repositories`、`evaluate_wiki_staleness`、`verify_markdown_file` |
| YAML Frontmatter、`repo-wiki.json`、引用语法与 MCP 协议契约 | [元数据、引用与 MCP 契约](contracts/frontmatter-and-mcp.md) | `parse_frontmatter`、`CITATION_RE`、`TOOLS_SPEC` |
| 自举提交锁坑、自动探测边界、解析器限制与设计取舍 | [设计决策与坑点](gotchas-and-decisions.md) | `_auto_discover_manifest`、`PARSER_VERSION` |
