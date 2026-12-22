# 项目范围与跨仓追踪

仓库清单按以下顺序获取：显式传入的 `--manifest` / `--repo` -> 工作区根目录或 `--wiki-dir` 上级自动探测到的 `repo-wiki.json` -> Agent Instructions 配置 -> 当前单仓 Git 根目录（自动以目录名为别名、默认 `HEAD`）。工作区中的无关项目、源码内远端地址和子模块 URL 仅作线索。

## 固定一次回答使用的版本

初始化时列出全部已绑定仓库。日常问答先按职责、术语和 Wiki 路由选相关仓库，追到接口边界时再加入对端。按以下优先级解析各仓基准版本：

1. 用户明确指定的版本或提交；
2. 项目发布清单或 Wiki `00-index.md` 锁定的配套版本；
3. `repo-wiki.json` / Agent Instructions 指定的默认引用；
4. 本地 `HEAD`。

指定引用不存在时标记该仓缺失，继续处理其他可用仓库。用户只给产品版本时先查已有版本映射；无法确认跨仓配套关系时，分别标明各自提交并说明组合尚待确认。

## 本地侦察与符号图脚本

本地检出可用 Python 3.10+ 和 Git 运行以下只读脚本（单仓或在含 `repo-wiki.json` 的目录下可免参数直接运行；`--repo` 可覆盖清单里的同名别名）：

```bash
# 1. 结构盘点（提交 SHA、语言分布、构建文件、接口/协议文件、二级目录分布）
python "<SKILL_DIR>/scripts/project_snapshot.py"

# 2. Aider 风格符号引用图 + Personalized PageRank 架构骨架（适合建档规划与聚焦取证）
python "<SKILL_DIR>/scripts/repo_map.py" --format text --max-files 30 --max-lines 200
python "<SKILL_DIR>/scripts/repo_map.py" --focus "sleep_mgr" --format text

# 3. 跨文件 / 跨仓精确符号定义与引用查询（替代多轮盲目 git grep）
python "<SKILL_DIR>/scripts/repo_map.py" --symbol SleepEvt --symbol pm_enter_sleep
```

`repo_map.py` 通过单次 `git cat-file --batch` 直接读取固定提交下的对象，不受工作树未提交修改影响，支持 Python（AST）、C/C++、TypeScript/JavaScript、Go、Rust、Java/Kotlin 和 Protobuf/IDL。退出码为 1 时读取对应仓库的 `error` 字段并保留可用部分；缺少 Python 时按 [源码取证方法](source-tracing.md) 手工查询。

## 验证跨仓关系

1. 用 `repo_map.py --symbol` 或 `git grep` 找到生产端调用点和实际发送条件，记录消息 ID、Topic、接口签名或配置键。
2. 在协议仓或共享头文件核对定义、版本与序列化规则；到消费端查相同标识的注册、回调、处理分支及最终行为。
3. 对照双方构建目标、平台宏、产品配置及依赖版本，区分测试替身（Mock/Fake）和实际生效实现。同名符号或目录只能作为线索。
4. 每一跳使用 `别名@提交:路径:行号`（可附行范围如 `:42-68`）标注依据，并在回答中明确各仓完整 SHA。对端不可读时只确认到发送或接口边界。跨仓 Git 历史分别查询，使用协议版本、发布清单或关联 Issue 对齐。
