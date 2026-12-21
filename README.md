# repo-qa

面向**问答 Agent 与代码库知识沉淀**的通用 Skill：不用搭建 Web 站点，专注于构建一份**高信噪比、可验证、可增量保鲜的 Agent-First Wiki**，并驱动 Agent 在单仓或多仓库项目中完成精准的源码级问答。

兼容纯本地 `.wiki/` 目录（可放到任何支持 Agent Skills 的工具中离线/本地使用），也兼容团队协作环境（如 Multica 工作区文档）。

## 核心设计思路

给人类浏览的文档站喜欢平铺目录和长篇介绍；**给问答 Agent 用的 Wiki** 需要解决的是跨文件迷路、命名黑话映射、隐式契约和文档过期失真：

1. **分层“4+1”导航结构（而非按文件夹流水账）**
   - `00-index.md`：总路由表（多仓清单与基准 SHA + 业务术语到代码符号映射 + 问题路由表）。
   - `01-architecture.md`：构建入口、平台/产品配置覆盖链、真实实现与测试替身分界。
   - `flows/*.md`：核心端到端调用链（触发条件 + 精简 Mermaid 图 + `别名@提交:路径:行号` 逐跳表）。
   - `contracts/*.md`：跨模块/跨仓契约（IPC 消息、Proto/IDL、配置键、编译宏矩阵）。
   - `gotchas-and-decisions.md`：设计原因、历史 Bug 修复边界与反直觉坑点。
2. **可机读保鲜元数据（Frontmatter + `watched_paths`）**
   - 每页 Wiki 头部锁定基准 `repos` 完整 SHA 与依赖路径 `watched_paths`。问答前用 `git diff` 几毫秒就能判断某页是否仍然可信、或具体哪几个文件发生了变动。
3. **确定性证据护栏**
   - 不靠模型自觉：写入前运行 `verify_citations.py` 校验文中每处 `别名@提交:路径:行号` 是否真实存在、行号是否越界，并检查 Mermaid 结构语法。
4. **冷启动骨架 + 问答反哺沉淀**
   - 首次接入先建高价值核心骨架，日常复杂问答如果追出了跨仓新链路或历史原因，附带可确认的 Wiki 增量补丁草稿，人工批准后合并，让 Wiki 越用越准。

## 快速接入

### 1. 挂载 Skill
在你的 Agent 环境（如 Antigravity、Claude Code、Codex 或 Multica）导入本仓库，或将根目录的 `SKILL.md`、`references/` 和 `scripts/` 打包导入。

### 2. 配置项目仓库（单仓可免配置）
- **单仓项目**：直接在工作区对话即可，Agent 会按当前 Git 根目录处理。
- **多仓项目**：推荐在项目目录创建 `repo-wiki.json`（或在 Agent Instructions 中声明仓库别名、职责、路径与默认引用）：

```json
{
  "wiki_dir": ".wiki",
  "repositories": [
    { "alias": "power", "root": "../power", "ref": "main", "role": "电源状态" },
    { "alias": "protocol", "root": "../protocol", "ref": "v2.1", "role": "消息定义" },
    { "alias": "mqtt", "root": "../mqtt", "ref": "release/2.x", "role": "网络重连" }
  ]
}
```

### 3. 发起首次建档或日常问答
* **首次建档**：
  > 首次接入本项目，请根据 `repo-wiki.json` 盘点仓库并规划 `.wiki/` 目录大纲，先展示大纲和首批草稿，通过引用校验后等我确认再落盘。
* **增量同步**：
  > 检查 `.wiki/` 相对各仓最新分支的过期情况，对受影响的页面起草更新，校验后给我确认。
* **日常问答**：
  > 休眠后 MQTT 还会重连吗？QNX 和 Android 行为一致吗？

## 工具脚本（Python 3.10+，零外部依赖）

所有脚本均在只读隔离环境下调用 Git（强制 `--no-replace-objects`、`GIT_NO_LAZY_FETCH=1`、`GIT_ALLOW_PROTOCOL=none`、`GIT_OPTIONAL_LOCKS=0`）：

```bash
# 1. 多仓结构盘点（提交 SHA、语言分布、构建入口、协议/头文件线索、二级目录分布）
python scripts/project_snapshot.py --manifest repo-wiki.json
# 或不建 manifest 直接传参：
python scripts/project_snapshot.py --repo power /workspace/power main --repo mqtt /workspace/mqtt release/2.x

# 2. Wiki 过期检测（基于各页 Frontmatter 的 repos 与 watched_paths）
python scripts/wiki_staleness.py --wiki-dir .wiki --manifest repo-wiki.json

# 3. 证据引用与 Mermaid 语法校验（校验 alias@sha:path:line、watched_paths 与 Mermaid 块）
python scripts/verify_citations.py --wiki-dir .wiki --manifest repo-wiki.json --require-frontmatter
```

运行本地脚本测试：

```bash
python -m unittest discover -s tests -v
```

## 文档索引

- [Skill 入口](SKILL.md)
- [Agent-First Wiki 规范](references/wiki-layout.md)
- [初始化、增量同步与发布](references/initialization.md)
- [项目范围与跨仓追踪](references/project-scope.md)
- [知识库、Wiki 与历史记录检索](references/knowledge-retrieval.md)
- [源码取证方法](references/source-tracing.md)
