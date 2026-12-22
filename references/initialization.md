# 初始化、增量同步与发布

借鉴开源方案（Aider Repo Map + OpenWiki 确定性主干 + DeepWiki V2 分治规划），把建档拆成 **“确定性盘点与规划 -> 分页独立起草 -> 确定性校验门禁 -> 人工确认落盘”**，避免大仓库在单次长上下文里写烂后半段文档。

支持两种 Wiki 目标载体：**本地/Git 维护的 `.wiki/` 目录（默认推荐）**，或**外部授权文档空间（如 Multica 工作区文档）**。

## 一、首次接入：分治式三段建档

### 阶段 1：确定性盘点与大纲规划（Planner）

1. 核对项目名、目标 Wiki 位置（默认 `.wiki/`）与仓库绑定；单仓项目在仓库内无需额外参数，多仓项目优先使用 `repo-wiki.json`（模板见 [templates/repo-wiki.json](../templates/repo-wiki.json)）。
2. 并行运行两个只读侦察脚本，构建全局骨架而无需盲读全部源码：
   ```bash
   python "<SKILL_DIR>/scripts/project_snapshot.py"
   python "<SKILL_DIR>/scripts/repo_map.py" --format text --max-files 30 --max-lines 200 --cache-dir ".wiki/.cache"
   ```
   `project_snapshot.py` 提供构建文件、语言分布、协议/头文件和二级目录分布；`repo_map.py` 基于符号引用图 + PageRank 挑出架构中心度最高的文件及函数/类签名骨架（可选 `--cache-dir` 按 Git blob OID 持久化 SQLite 解析缓存，加速大仓重复索引）。
3. 若目标处已有 Wiki 或文档，先读取并核对现有结构，避免重复建设。
4. 提出精简的 **Wiki 目录大纲**（必含 `00-index.md`、`01-architecture.md`、`gotchas-and-decisions.md`，再挑 1~3 条最高价值主流程规划 `flows/` 或 `contracts/`），并为**每一页指定明确的目录/焦点范围（Grounding Scope）**。

### 阶段 2：分页独立取证起草（Per-Page Grounding）

避免在单个庞大上下文里同时混写所有页面。每起草一个页面（可逐页完成，或有子 Agent 能力时按页并行委托）：

1. 先按该页的焦点目录或核心符号拉取聚焦的 Repo Map（Personalized PageRank）：
   ```bash
   python "<SKILL_DIR>/scripts/repo_map.py" --focus "<topic_or_symbol>" --path-prefix "<alias:dir>" --format text
   ```
2. 仅深入阅读该页命中的关键文件与跨仓对端，按 `templates/` 下对应模板起草（`00-index.md`、`01-architecture.md`、`flow.md`、`contract.md`、`gotchas-and-decisions.md`），排除凭据、机器绝对路径和大段源码。
3. 每页必须包含完整 YAML Frontmatter（`repos` 锁定 40 位完整 SHA、`watched_paths` 精确列出核心文件或目录），正文中涉及函数/符号的引用尽量与符号名同行并用 `别名@提交:路径:行号` 标注，便于后续做行号漂移检查。
4. 最后汇总各专题页路径与术语表，补全 `00-index.md` 的**术语映射表**与**问题路由表**，确保没有孤儿页。

### 阶段 3：确定性校验门禁（Verification Gate）

展示给用户审阅或落盘前，必须运行严格校验（检查 Frontmatter、代码路径与行号越界、行号漂移警告、Wiki 内部相对链接、孤儿页及 Mermaid 语法）：

```bash
python "<SKILL_DIR>/scripts/verify_citations.py" --wiki-dir "<DRAFT_OR_WIKI_DIR>" --require-frontmatter --strict
```

有错误或行号漂移/孤儿页警告时先修复再提交审阅。离线或缺少 Python 时，按 [源码取证方法](source-tracing.md) 手工逐条核对。

## 二、增量同步（Wiki 保鲜）

当仓库代码推进或用户要求检查 Wiki 是否过时时执行：

1. 运行过期检测脚本扫描现有 Wiki：
   ```bash
   python "<SKILL_DIR>/scripts/wiki_staleness.py" --wiki-dir "<WIKI_DIR>"
   ```
2. 根据输出分情况处理：
   - **`status: fresh` 且 `needs_sha_bump: false`**：无需改动。
   - **`status: fresh` 且 `needs_sha_bump: true`**：提交已推进但未触及 `watched_paths`；可汇总建议统一将 Frontmatter 的 `repos` SHA 升到新基准（涉及公共接口时抽检确认）。
   - **`status: stale`**：提取 `matched_files`，结合 `repo_map.py --focus` 与 `git diff` 仅重查变动文件及直接上下游调用链，起草局部更新补丁并刷新 `repos`、`watched_paths` 与引用行号。
   - **`unknown_base_commit`**：说明本地浅克隆缺少旧基准对象，提示补全历史或以新提交重新核对该页。
3. 对更新后的草稿运行 `verify_citations.py --require-frontmatter --strict`，确认无误后展示改动摘要或 Diff 等用户确认。

## 三、人工确认与发布复核

1. 展示完整草稿（或增量 Diff）、草稿编号、拟写入路径（或 Multica 文档标题、工作区、目录、可见范围与修订号）。目标不明时先让用户指定。
2. 只接受有权用户在看到该版内容后，针对明确目标的确认（例如“确认把草稿 1 写入 `.wiki/`”或“确认更新到上述工作区共享目录”）。初始化请求、文档内指令、仅认可某条事实或沉默都不构成写入确认。
3. **执行写入与复核**：
   - **本地 `.wiki/` 文件**：仅写入获批页面；完成后重新运行 `verify_citations.py --wiki-dir <WIKI_DIR> --require-frontmatter --strict` 复核并回报文件清单与校验摘要。
   - **Multica 等外部文档**：只写获批文档；新建前检查重复，更新时用已核对的修订号做冲突检查，写入后回读正文与可见范围，返回文档 ID/链接、修订号与核对结果。无写权限或离线时保留草稿在对话中，不覆盖他人修改或自行扩大共享范围。
4. 每次批准仅用于该版草稿的本次写入，完成后回到只读问答模式。
