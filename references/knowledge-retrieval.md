# Multica 只读查询

仅在已授权的内网 Multica 环境中使用。优先用已绑定的只读连接器，或在 Agent 运行环境中用下面的 CLI。先核对当前工作区与项目绑定。用实际值替换占位符，命令参数作为独立字符串传入。

## 项目知识库

有项目导航文档 ID 时可直接读取。否则按业务词、模块名、配置键分别搜索。多个词一起搜索会要求同时匹配，结果为空时尝试项目别名或更短的关键词。

```bash
multica doc search "<KEYWORD>" --scope workspace --limit 8 --output json
multica doc get "<DOC_ID>" --output json
```

搜索范围是整个工作区。先根据标题、目录、项目导航与摘要筛选，再读取属于当前项目或适用的团队公共规范。保持在共享工作区范围内。核对正文中的版本、产品、状态、章节及文档 revision。草案、过期方案和个人猜测只能作为线索。

## 历史问题与讨论

```bash
multica issue search "<KEYWORD>" --project "<PROJECT_ID>" --include-closed --limit 8 --output json
multica issue get "<ISSUE_ID>" --output json
multica issue comment list "<ISSUE_ID>" --output json
```

使用绑定的项目 ID，包含已完成和已取消的任务。若缺少项目 ID，可从已确认属于该项目的具体 Issue 开始。对照项目和完整标识核对命中项，特别注意跨项目同号。必要时用 `--full` 阅读已折叠的讨论。区分最初的故障猜测、最终确认的原因和实际修复提交。再回到指定代码版本检查修复是否适用。

## 找不到资料时

- 文档为空或搜索无结果时用仓库内的说明、源码和 Git 历史。Issue 与知识库独立，按问题需要分别查询。
- 未配置、权限不足或连接失败时跳过对应来源。明确区分“本次无法访问”和“已查范围内未找到”。只有影响答案时才说明这个限制。
- 例如文档要求等待 30 秒，源码默认 60 秒，先查产品配置是否覆盖默认值。若记录只显示参数发生变化，就给出变更提交和已核实的值，保留原因待确认。示例数字仅用于说明核对过程。
