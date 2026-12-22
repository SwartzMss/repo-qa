# repo-qa

面向**问答 Agent 与代码库知识沉淀**的通用 Skill + 本地只读 MCP 工具链：不搭建 Web 站点，借鉴 **Aider Repo Map（符号图 + Personalized PageRank）**、**OpenWiki（确定性脚本主干 + 引用/图完整性门禁）** 与 **DeepWiki V2（分治建档）** 的开源工程思路，为单仓与多仓库项目构建一份**高信噪比、可校验、可增量保鲜的 Agent-First Wiki**。

兼容纯本地 `.wiki/` 目录（可挂载到 Antigravity、Claude Code、Codex、Cursor 等任意支持 Agent Skills 或 MCP 的环境），也兼容团队协作环境（如 Multica 工作区文档）。本仓库自带一份通过严格门禁校验的示范知识库：[.wiki/00-index.md](.wiki/00-index.md)。

## 核心设计思路

1. **Aider 风格符号图与架构骨架（`scripts/repo_map.py`）**
   - 单次 `git cat-file --batch` 在固定提交上提取源码定义与跨仓引用，纯 Python Personalized PageRank 挑出架构核心模块，支持 `--symbol` 跨仓查定义/调用方，并支持 `--cache-dir` 按 Git blob OID 做 SQLite 持久化解析缓存（只重新解析变更文件）。
2. **分层“4+1”导航与分治建档（`templates/`）**
   - `00-index.md`（总路由 + 术语词典）、`01-architecture.md`（构建与配置覆盖）、`flows/*.md`（核心调用链）、`contracts/*.md`（跨仓契约）、`gotchas-and-decisions.md`（设计意图与历史坑点）。
   - 采用 **Planner 规划 -> 分页聚焦取证起草 -> 确定性门禁校验**，避免大仓库单次上下文写烂后半段文档。
3. **可机读保鲜元数据与 CI 门禁（`scripts/wiki_staleness.py` + `.github/workflows/wiki-check.yml`）**
   - 每页顶部 Frontmatter 锁定 `repos` 完整 SHA 与精确 `watched_paths`。问答前与 CI 中几毫秒即可判断某页是否可信、或精确到哪几个文件过期。
4. **严格引用、行号漂移与图完整性门禁（`scripts/verify_citations.py`）**
   - 写入前自动核对：`watched_paths` 与 `别名@SHA:路径:行号` 真实存在且未越界、同行代码符号是否在引用行号 ±5 行内出现（防行号张冠李戴）、Wiki 内部相对链接不断链、无孤儿页（全页可从 `00-index.md` 到达），以及 Mermaid 结构语法检查。
5. **零依赖本地只读 MCP Server（`scripts/mcp_server.py`）**
   - 直接通过标准库 JSON-RPC 2.0 over stdio 暴露 6 个只读工具（`wiki_overview`、`wiki_read_page`、`wiki_search`、`repo_map`、`repo_symbol`、`repo_read_file`），让任意支持 MCP 的 IDE/Agent 都能共享同一份 `.wiki/`。

## 快速接入

### 1. 作为 Skill 挂载
在你的 Agent 环境导入本仓库，或将根目录的 `SKILL.md`、`references/`、`templates/` 和 `scripts/` 打包导入。

### 2. 作为只读 MCP Server 接入（可选）
在 Cursor / Claude Code / Antigravity / Codex 等 MCP 客户端中配置：

```json
{
  "mcpServers": {
    "repo-qa": {
      "command": "python",
      "args": [
        "-B",
        "/path/to/repo-qa/scripts/mcp_server.py",
        "--wiki-dir", "/path/to/project/.wiki",
        "--cache-dir", "/path/to/project/.wiki/.cache"
      ]
    }
  }
}
```
多仓项目可追加 `--manifest /path/to/project/repo-wiki.json`（或将 `repo-wiki.json` 放在 `.wiki` 同级目录由脚本自动发现）。

### 3. 配置项目仓库（单仓免配置）
- **单仓项目**：直接在仓库根目录运行，所有脚本会自动探测当前 Git 根目录（以目录名作别名、`HEAD` 作默认引用）。
- **多仓项目**：复制 [templates/repo-wiki.json](templates/repo-wiki.json) 到工作区根目录并改好路径，或在 Agent Instructions 中声明仓库绑定。

## 工具脚本（Python 3.10+，零外部依赖）

所有脚本均在只读隔离环境下调用 Git（强制 `--no-replace-objects`、`GIT_NO_LAZY_FETCH=1`、`GIT_ALLOW_PROTOCOL=none`、`GIT_OPTIONAL_LOCKS=0`）：

```bash
# 1. 仓库盘点（提交 SHA、语言分布、构建入口、协议/头文件线索、二级目录分布）
python -B scripts/project_snapshot.py

# 2. Aider 风格 Repo Map（支持 SQLite OID 缓存）与跨仓符号/引用查询
python -B scripts/repo_map.py --format text --max-files 30 --max-lines 200 --cache-dir .wiki/.cache
python -B scripts/repo_map.py --focus "sleep_mgr" --format text --cache-dir .wiki/.cache
python -B scripts/repo_map.py --symbol SleepEvt --symbol pm_enter_sleep --cache-dir .wiki/.cache

# 3. Wiki 过期检测（基于 Frontmatter 的 repos 与 watched_paths）
python -B scripts/wiki_staleness.py --wiki-dir .wiki --fail-on-stale

# 4. 严格校验（代码引用、行号漂移、Wiki 相对链接、孤儿页与 Mermaid 结构）
python -B scripts/verify_citations.py --wiki-dir .wiki --require-frontmatter --strict

# 5. 运行本地只读 MCP Server（JSON-RPC 2.0 over stdio）
python -B scripts/mcp_server.py --wiki-dir .wiki --cache-dir .wiki/.cache
```

运行本地自动化测试：

```bash
python -B -m unittest discover -s tests -v
```

## 文档索引

- [示范 Agent Wiki（本仓自举）](.wiki/00-index.md)
- [Skill 入口](SKILL.md)
- [Agent-First Wiki 规范](references/wiki-layout.md)
- [初始化、增量同步与发布](references/initialization.md)
- [项目范围与跨仓追踪](references/project-scope.md)
- [知识库、Wiki 与历史记录检索](references/knowledge-retrieval.md)
- [源码取证方法](references/source-tracing.md)
- [页面与配置模板](templates/)
- [CI 自动校验工作流](.github/workflows/wiki-check.yml)
