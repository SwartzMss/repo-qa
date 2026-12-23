---
topic: frontmatter-and-mcp
repos:
  repo-qa: 0a33d7d1fa809549c44b52ddba127a887427b715
watched_paths:
  - repo-qa:scripts/git_common.py
  - repo-qa:scripts/verify_citations.py
  - repo-qa:scripts/mcp_server.py
  - repo-qa:templates/repo-wiki.json
updated_at: 2026-12-23
---

# 元数据、引用与 MCP 契约

## 核心契约对照表

| 契约项 | 定义位置 | 解析 / 校验方 | 格式与约束 |
| --- | --- | --- | --- |
| YAML Frontmatter | `parse_frontmatter()` `repo-qa@0a33d7d1fa809549c44b52ddba127a887427b715:scripts/git_common.py:279-358` | `wiki_staleness.py`、`verify_citations.py` | 仅支持标量、`repos` 映射（7~40 位十六进制 SHA）与 `watched_paths` 列表（`alias:path`） |
| 源码引用语法 | `CITATION_RE` `repo-qa@0a33d7d1fa809549c44b52ddba127a887427b715:scripts/verify_citations.py:28-32` | `verify_markdown_file()` | `alias@sha:path:line` 或 `:start-end`（支持 `L` 前缀），跳过围栏代码块 |
| 行号漂移规则 | `_extract_code_symbols_on_line()` `repo-qa@0a33d7d1fa809549c44b52ddba127a887427b715:scripts/verify_citations.py:70-91` | `verify_markdown_file()` | 普通行单引用或 Markdown 表格单格单引用出现反引号代码符号时，核对 `±5` 行窗口 |
| 仓库清单 `repo-wiki.json` | `repo-qa@0a33d7d1fa809549c44b52ddba127a887427b715:templates/repo-wiki.json:1-22` | `load_repo_specs()` `repo-qa@0a33d7d1fa809549c44b52ddba127a887427b715:scripts/git_common.py:167-230` | `repositories` 数组项含 `alias`、`root`（相对路径基于清单目录解析）、`ref`、可选 `role` |
| SQLite OID 缓存表 | `_BlobParseCache` `repo-qa@0a33d7d1fa809549c44b52ddba127a887427b715:scripts/repo_map.py:219-243` | `index_repositories()` | WAL 模式，联合主键 `(oid, language, parser_version)`，改解析规则需递增 `PARSER_VERSION` |

## 只读 MCP 工具契约（JSON-RPC 2.0 over stdio）

由 `TOOLS_SPEC`（`repo-qa@0a33d7d1fa809549c44b52ddba127a887427b715:scripts/mcp_server.py:29-110`）声明，经 `handle_message()`（`repo-qa@0a33d7d1fa809549c44b52ddba127a887427b715:scripts/mcp_server.py:337-398`）路由，按单行 UTF-8 换行分隔收发，并对 `null`/异常参数和超时做防御拦截不崩溃：

| 工具名 | 参数 | 只读安全边界 |
| --- | --- | --- |
| `wiki_overview` | 无 | 读取 `00-index.md` 并附带实时全量新鲜度摘要 |
| `wiki_read_page` | `page` | `_safe_wiki_path()`（`repo-qa@0a33d7d1fa809549c44b52ddba127a887427b715:scripts/mcp_server.py:131-143`）禁止路径穿越与非 `.md` 读取 |
| `wiki_search` | `query`, `max_hits?` | 上限 100 条，结果附带每页实时 `status` |
| `repo_map` | `focus?`, `path_prefix?`, `max_files?`, `max_lines?` | 上限 100 文件 / 600 行，固定提交只读索引 |
| `repo_symbol` | `symbol`, `max_refs?` | 上限 100 条引用，跨仓查定义与调用点 |
| `repo_read_file` | `alias`, `path`, `ref?`, `start_line?`, `end_line?` | 仅通过 `git show` 读 blob，单次最多返回 200 行 |
