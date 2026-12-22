# repo-qa

面向**问答 Agent 与代码库知识沉淀**的通用 Skill：不搭建 Web 站点，借鉴 **Aider Repo Map（符号图 + Personalized PageRank）**、**OpenWiki（确定性脚本主干 + 引用/图完整性门禁）** 与 **DeepWiki V2（分治建档）** 的开源工程思路，专注于为单仓与多仓库项目构建一份**高信噪比、可校验、可增量保鲜的 Agent-First Wiki**。

兼容纯本地 `.wiki/` 目录（可挂载到 Antigravity、Claude Code、Codex、Cursor 等任意支持 Agent Skills 的环境离线/本地使用），也兼容团队协作环境（如 Multica 工作区文档）。

## 核心设计思路

1. **Aider 风格符号图与架构骨架（`scripts/repo_map.py`）**
   - 通过单次 `git cat-file --batch` 在固定提交上直接解析源码定义与跨文件/跨仓引用，用纯 Python Personalized PageRank 找出架构核心模块，替代盲目多轮 `git grep`；同时支持 `--symbol` 跨仓查定义与引用方。
2. **分层“4+1”导航与分治建档（`templates/`）**
   - `00-index.md`（总路由 + 术语词典）、`01-architecture.md`（构建与配置覆盖）、`flows/*.md`（核心调用链）、`contracts/*.md`（跨仓契约）、`gotchas-and-decisions.md`（设计意图与历史坑点）。
   - 建档采用 **Planner 规划 -> 分页聚焦取证起草 -> 确定性门禁校验**，避免大仓库单次上下文写烂后半段文档。
3. **可机读保鲜元数据（`scripts/wiki_staleness.py`）**
   - 每页顶部 Frontmatter 锁定 `repos` 完整 SHA 与精确 `watched_paths`。问答前几毫秒即可判断某页是否可信、或精确到哪几个文件过期。
4. **严格引用、行号漂移与图完整性门禁（`scripts/verify_citations.py`）**
   - 写入前自动核对：`watched_paths` 与 `别名@SHA:路径:行号` 真实存在且未越界、同行代码符号是否在引用行号 ±5 行内出现（防行号张冠李戴）、Wiki 内部相对链接不断链、无孤儿页（全页可从 `00-index.md` 到达），以及 Mermaid 结构语法检查。
5. **冷启动骨架 + 问答反哺沉淀**
   - 首次接入只建核心骨架，日常复杂问答若追出新跨仓链路或隐式契约，附带待确认的增量更新补丁，经人工确认后合并。

## 快速接入

### 1. 挂载 Skill
在你的 Agent 环境导入本仓库，或将根目录的 `SKILL.md`、`references/`、`templates/` 和 `scripts/` 打包导入。

### 2. 配置项目仓库（单仓免配置）
- **单仓项目**：直接在仓库根目录运行，所有脚本会自动探测当前 Git 根目录（以目录名作别名、`HEAD` 作默认引用）。
- **多仓项目**：复制 [templates/repo-wiki.json](templates/repo-wiki.json) 到工作区根目录并改好路径（所有脚本会自动发现同级或上级目录的 `repo-wiki.json`），或在 Agent Instructions 中声明仓库绑定。

### 3. 常用指令示例
- **首次建档**：
  > 首次接入本项目，请先盘点仓库并生成 Repo Map 规划 `.wiki/` 目录大纲，再按 `templates/` 分页起草首批核心页面，通过 `--strict` 引用校验后展示给我确认落盘。
- **增量同步**：
  > 检查 `.wiki/` 相对各仓最新分支的过期情况，仅对受影响的页面起草更新，校验通过后给我确认。
- **日常问答**：
  > 休眠后 MQTT 还会重连吗？QNX 和 Android 行为一致吗？

## 工具脚本（Python 3.10+，零外部依赖）

所有脚本均在只读隔离环境下调用 Git（强制 `--no-replace-objects`、`GIT_NO_LAZY_FETCH=1`、`GIT_ALLOW_PROTOCOL=none`、`GIT_OPTIONAL_LOCKS=0`）：

```bash
# 1. 仓库盘点（提交 SHA、语言分布、构建入口、协议/头文件线索、二级目录分布）
python scripts/project_snapshot.py

# 2. Aider 风格 Repo Map（PageRank 核心骨架）与跨仓符号/引用查询
python scripts/repo_map.py --format text --max-files 30 --max-lines 200
python scripts/repo_map.py --focus "sleep_mgr" --format text
python scripts/repo_map.py --symbol SleepEvt --symbol pm_enter_sleep

# 3. Wiki 过期检测（基于 Frontmatter 的 repos 与 watched_paths）
python scripts/wiki_staleness.py --wiki-dir .wiki --fail-on-stale

# 4. 严格校验（代码引用、行号漂移、Wiki 相对链接、孤儿页与 Mermaid 结构）
python scripts/verify_citations.py --wiki-dir .wiki --require-frontmatter --strict
```

多仓显式覆盖示例：在任意脚本后追加 `--manifest repo-wiki.json` 或 `--repo alias /path/to/repo ref`。

运行本地自动化测试：

```bash
python -B -m unittest discover -s tests -v
```

## 文档索引

- [Skill 入口](SKILL.md)
- [Agent-First Wiki 规范](references/wiki-layout.md)
- [初始化、增量同步与发布](references/initialization.md)
- [项目范围与跨仓追踪](references/project-scope.md)
- [知识库、Wiki 与历史记录检索](references/knowledge-retrieval.md)
- [源码取证方法](references/source-tracing.md)
- [页面与配置模板](templates/)
