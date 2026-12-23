---
topic: architecture
repos:
  repo-qa: 0a33d7d1fa809549c44b52ddba127a887427b715
watched_paths:
  - repo-qa:scripts/git_common.py
  - repo-qa:scripts/mcp_server.py
  - repo-qa:.github/workflows/wiki-check.yml
updated_at: 2026-12-23
---

# 架构与模块拓扑

## 模块依赖图

```mermaid
flowchart LR
    GC["scripts/git_common.py"]
    PS["scripts/project_snapshot.py"] --> GC
    RM["scripts/repo_map.py"] --> GC
    WS["scripts/wiki_staleness.py"] --> GC
    VC["scripts/verify_citations.py"] --> GC
    MCP["scripts/mcp_server.py"] --> GC
    MCP --> RM
    MCP --> WS
```

## 分层职责

| 层级 | 文件 | 核心入口 | 职责 |
| --- | --- | --- | --- |
| 公共基础设施 | `scripts/git_common.py` | `run_git()` `repo-qa@0a33d7d1fa809549c44b52ddba127a887427b715:scripts/git_common.py:20-33` | 只读 Git 隔离执行、批处理读 blob、自动发现仓库、Frontmatter 解析 |
| 侦察与索引 | `scripts/project_snapshot.py` | `inspect()` `repo-qa@0a33d7d1fa809549c44b52ddba127a887427b715:scripts/project_snapshot.py:72-116` | 输出目录骨架、语言占比、构建入口与协议/顶层及 `include/` 头文件线索 |
| 符号图与查询 | `scripts/repo_map.py` | `index_repositories()` `repo-qa@0a33d7d1fa809549c44b52ddba127a887427b715:scripts/repo_map.py:571-618` | 提取符号与引用、SQLite WAL OID 缓存、Personalized PageRank 与 `--symbol` 查询 |
| 新鲜度检测 | `scripts/wiki_staleness.py` | `evaluate_wiki_staleness()` `repo-qa@0a33d7d1fa809549c44b52ddba127a887427b715:scripts/wiki_staleness.py:194-221` | 对比各页 Frontmatter SHA 与目标提交的 `git diff` |
| 确定性校验门禁 | `scripts/verify_citations.py` | `verify_markdown_file()` `repo-qa@0a33d7d1fa809549c44b52ddba127a887427b715:scripts/verify_citations.py:394-569` | 校验引用、行号漂移、Wiki 相对链接、孤儿页和 Mermaid 语法 |
| 协议适配层 | `scripts/mcp_server.py` | `RepoQaMcpServer` `repo-qa@0a33d7d1fa809549c44b52ddba127a887427b715:scripts/mcp_server.py:114-398` | 将 Wiki 与代码只读能力以 MCP stdio JSON-RPC 暴露给任意客户端 |

## 仓库绑定覆盖顺序

`load_repo_specs()`（`repo-qa@0a33d7d1fa809549c44b52ddba127a887427b715:scripts/git_common.py:167-230`）按以下优先级解析仓库绑定：

1. 显式传入的 `--repo ALIAS ROOT REF`（覆盖 `--manifest` 中的同名别名）；
2. 显式传入的 `--manifest <PATH>`；
3. 自动探测到的 `repo-wiki.json`（按 `auto_search_dirs` -> `Path.cwd()` -> 当前 Git 根目录顺序查找，不跨出 Git 根目录向上污染）；
4. 当前目录所属的单个 Git 仓库根目录（别名取目录名，默认引用 `HEAD`）。

## 验证与 CI 门禁

- 本地测试入口：`tests/test_scripts.py`（`RepoQaScriptsTest` `repo-qa@0a33d7d1fa809549c44b52ddba127a887427b715:tests/test_scripts.py:64-65`），使用临时多仓 Git 环境覆盖全部脚本与 stdio MCP 子进程。
- CI 工作流：`repo-qa@0a33d7d1fa809549c44b52ddba127a887427b715:.github/workflows/wiki-check.yml:1-31`（要求 `fetch-depth: 0` 以保留基线提交对象供 `wiki_staleness.py` 做 diff）。
