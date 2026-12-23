---
topic: wiki-lifecycle
repos:
  repo-qa: 0a33d7d1fa809549c44b52ddba127a887427b715
watched_paths:
  - repo-qa:SKILL.md
  - repo-qa:references/initialization.md
  - repo-qa:scripts/repo_map.py
  - repo-qa:scripts/wiki_staleness.py
  - repo-qa:scripts/verify_citations.py
updated_at: 2026-12-23
---

# Wiki 生命周期与问答链路

- **触发条件**：首次建档、日常代码问答、增量同步（Sync）或 CI 校验。
- **核心约束**：所有查证步骤均在固定提交 SHA 上只读执行，写入或发布 Wiki 必须经人工确认。

## 端到端协作时序

```mermaid
sequenceDiagram
    participant U as User or Agent
    participant PM as project_snapshot / repo_map
    participant WS as wiki_staleness
    participant VC as verify_citations
    participant W as .wiki Markdown

    U->>PM: 1. 盘点仓库 + PageRank 骨架规划
    PM-->>U: 提交 SHA、构建/接口线索与聚焦骨架
    U->>W: 2. 按 templates/ 分页起草草稿
    U->>VC: 3. 运行 --require-frontmatter --strict 门禁
    VC-->>U: 0 errors & 0 warnings
    Note over U,W: 人工确认后写入并复核
    U->>WS: 4. 日常问答 / Sync 前检查新鲜度
    WS-->>U: fresh 或 stale(matched_files)
```

## 逐跳定位表

| 跳数 | 阶段 | 关键符号 | 源码位置 | 关键动作 / 条件 |
| --- | --- | --- | --- | --- |
| 1 | 批量读取固定提交 | `list_tree_blobs()` / `read_blobs_by_oids()` | `repo-qa@0a33d7d1fa809549c44b52ddba127a887427b715:scripts/git_common.py:64-113` | `ls-tree -l -z` 过滤大小与目录后，单次 `cat-file --batch` 读出对象 |
| 2 | 缓存命中与符号提取 | `_index_repository()` | `repo-qa@0a33d7d1fa809549c44b52ddba127a887427b715:scripts/repo_map.py:478-568` | 若传入 `--cache-dir`，先按 `(oid, language)` 查 SQLite，仅解析未命中文件 |
| 3 | PageRank 与骨架筛选 | `_compute_pagerank()` / `_definition_priority()` | `repo-qa@0a33d7d1fa809549c44b52ddba127a887427b715:scripts/repo_map.py:621-705` | 过滤通用文件名后建符号引用图，按 `--focus` 排序并优先展示公开类型/函数 |
| 4 | 符号定义与引用查询 | `query_symbols()` | `repo-qa@0a33d7d1fa809549c44b52ddba127a887427b715:scripts/repo_map.py:719-778` | 命中缓存的文件通过 `_hydrate_lines_for_items()` 按需懒加载行内容 |
| 5 | 过期影响判定 | `_check_repo_staleness()` | `repo-qa@0a33d7d1fa809549c44b52ddba127a887427b715:scripts/wiki_staleness.py:62-136` | 若基线提交不在本地返回 `unknown_base_commit`；否则对比 `watched_paths` |
| 6 | 严格门禁校验 | `verify_markdown_file()` | `repo-qa@0a33d7d1fa809549c44b52ddba127a887427b715:scripts/verify_citations.py:394-569` | 校验 Frontmatter、路径行号、±5 行符号漂移（含表格逐格）、相对链接与 Mermaid |
| 7 | 孤儿页可达性检查 | `_find_orphan_pages()` | `repo-qa@0a33d7d1fa809549c44b52ddba127a887427b715:scripts/verify_citations.py:572-597` | 从 `00-index.md` 做 BFS，标记不可达页面为 `orphan_page` |

## 例外分支

- **浅克隆缺历史**：`commit_exists()` 返回 `False` 时，`wiki_staleness.py` 标记 `unknown_base_commit` 而不报错崩溃，提示补全历史或重新核对。
- **超大仓库保护**：`_index_repository()` 跳过超过 `max_file_bytes`（默认 256 KB）的文件、二进制对象与 `IGNORED_DIRS`，超过 `max_scan_files`（默认 3000）时优先保留非测试源码并置 `scan_truncated: true`。
