# 项目范围与跨仓追踪

优先从项目根目录的 `repo-wiki.json`（参见 [Agent Wiki 规范](wiki-layout.md)）或 Agent Instructions 读取仓库清单；若当前工作区仅包含单个 Git 仓库且无显式配置，可直接将该仓作为默认单仓（别名可取仓库目录名）。工作区中的其他无关项目、源码内远端地址和子模块 URL 仅作线索。

## 固定一次回答使用的版本

初始化时列出全部已绑定仓库。日常问答先按职责、术语和 Wiki 路由选相关仓库，追到接口边界时再加入对端。按以下优先级解析各仓基准版本：

1. 用户明确指定的版本或提交；
2. 项目发布清单或 Wiki `00-index.md` 锁定的配套版本；
3. `repo-wiki.json` / Agent Instructions 指定的默认引用；
4. 本地 `HEAD`。

指定引用不存在时标记该仓缺失，继续处理其他可用仓库。用户只给产品版本时先查已有版本映射；无法确认跨仓配套关系时，分别标明各自提交并说明组合尚待确认。

## 使用本地仓库盘点脚本

本地检出可用 Python 3.10+ 和 Git 运行 `project_snapshot.py`（支持 `--manifest` 或 `--repo`，`--repo` 可覆盖清单里的同名别名）：

```bash
python "<SKILL_DIR>/scripts/project_snapshot.py" --manifest "<PROJECT>/repo-wiki.json"
# 或显式传参：
python "<SKILL_DIR>/scripts/project_snapshot.py" --repo power "<POWER_ROOT>" main --repo mqtt "<MQTT_ROOT>" release/2.x
```

脚本会只读输出每个仓库的：
- `commit`（解析后的完整 40 位 SHA）、`file_count`、`directories`（顶层目录）、`entry_files`（构建文件、`README.md`、`ARCHITECTURE.md`）；
- `top_languages`（按扩展名统计文件规模，快速判断技术栈）；
- `interface_files`（`.proto`、`.aidl`、`.thrift`、`openapi.*`、`include/` 下的公共头文件等跨仓接口线索）；
- `directory_summary`（二级目录文件分布，解决顶层目录过多或嵌套过深时抓不住重点的问题）。

退出码为 1 时读取对应仓库的 `error` 字段并保留可用部分。只读连接器或缺少 Python 时，按 [源码取证方法](source-tracing.md) 手工执行相同查询。

## 验证跨仓关系

1. 找到生产端的调用点和实际发送条件，记录消息 ID、Topic、接口签名或配置键。
2. 在协议仓或共享头文件核对定义、版本与序列化规则；到消费端查相同标识的注册、回调、处理分支及最终行为。
3. 对照双方构建目标、平台宏、产品配置及依赖版本，区分测试替身（Mock/Fake）和实际生效实现。同名符号或目录只能作为线索。
4. 每一跳使用 `别名@提交:路径:行号`（可附行范围如 `:42-68`）标注依据，并在回答中明确各仓完整 SHA。对端不可读时只确认到发送或接口边界。跨仓 Git 历史分别查询，使用协议版本、发布清单或关联 Issue 对齐。
