---
topic: gotchas-and-decisions
repos:
  repo-qa: 0a33d7d1fa809549c44b52ddba127a887427b715
watched_paths:
  - repo-qa:scripts/git_common.py
  - repo-qa:scripts/repo_map.py
  - repo-qa:scripts/verify_citations.py
  - repo-qa:scripts/mcp_server.py
updated_at: 2026-12-23
---

# 设计决策、坑点与边界

## 已确认设计取舍

- **零外部依赖标准库优先**：全部脚本仅依赖 Python 3.10+ 标准库（`ast`、`sqlite3`、`subprocess`、`re`、`json`），避免用户在内网/离线环境装 pip 包失败。非 Python 语言在 `_extract_non_python()`（`repo-qa@0a33d7d1fa809549c44b52ddba127a887427b715:scripts/repo_map.py:356-451`）已支持 C/C++ 指针返回（`type *fn(...)`）与 Allman 换行花括号，但仍属轻量词法解析，复杂 C++ 模板重载需回源核对。
- **骨架裁剪优先保留公开 API**：当单文件定义数超过预算上限时，`_definition_priority()`（`repo-qa@0a33d7d1fa809549c44b52ddba127a887427b715:scripts/repo_map.py:781-795`）按公开类型 -> 公开函数 -> 公开方法 -> 私有成员 -> 宏的顺序挑选后再按行号恢复展示，避免 `#define` 常量和私有辅助函数挤掉核心类与接口。
- **缓存必须显式 opt-in（`--cache-dir`）**：保持默认运行 100% 不落盘、不污染只读工作区；只有传入 `--cache-dir` 时 `_BlobParseCache`（`repo-qa@0a33d7d1fa809549c44b52ddba127a887427b715:scripts/repo_map.py:219-243`）才创建 WAL 模式的 `repo_map_cache.sqlite3`。
- **MCP 强制使用二进制 UTF-8 缓冲**：`scripts/mcp_server.py` 直接读写 `sys.stdin.buffer` / `sys.stdout.buffer`（`repo-qa@0a33d7d1fa809549c44b52ddba127a887427b715:scripts/mcp_server.py:442-465`），避免 Windows 默认 GBK/CP936 终端编码破坏 JSON-RPC 帧。

## 关键坑点警示

- **同仓存放 `.wiki/` 时的提交顺序**：如果把代码修改和 `.wiki/` 修改混在同一个提交里，`.wiki/` 无法引用该提交本身的 SHA（循环依赖）。正确做法是**先提交代码拿到 SHA，再基于该 SHA 生成并单独提交 `.wiki/`**；因为第二次提交只改动 `.wiki/`，不会命中代码 `watched_paths`，`wiki_staleness.py --fail-on-stale` 会稳定返回 `fresh`（`needs_sha_bump: true`）。
- **自动发现绝不能越出 Git 根目录**：`_auto_discover_manifest()`（`repo-qa@0a33d7d1fa809549c44b52ddba127a887427b715:scripts/git_common.py:139-153`）只检查显式传入目录、`cwd` 和当前 Git 根目录，避免在独立子仓运行脚本时误读父目录其他项目的 `repo-wiki.json`。
- **改动 `repo_map.py` 解析规则后必须递增版本号**：修改提取规则时务必递增 `PARSER_VERSION`（当前为 `2`，`repo-qa@0a33d7d1fa809549c44b52ddba127a887427b715:scripts/repo_map.py:30`），防止旧 SQLite 缓存继续返回过期符号。
- **跨平台相对链接禁止反斜杠**：`_check_relative_links()` 会直接拒绝 `\` 路径分隔符，强制统一使用 POSIX `/`；非表格单行含多个引用时不触发 `drift_symbols`（`repo-qa@0a33d7d1fa809549c44b52ddba127a887427b715:scripts/verify_citations.py:522-532`），Markdown 表格则按单元格分别校验。
