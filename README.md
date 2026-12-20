# repo-qa

一个业务项目对应一个 Multica Agent。项目可以包含一个仓库，也可以把服务、协议和平台适配拆在多个仓库。首次接入生成知识库初稿，人工确认后才写入 Multica。日常问答默认内网只读，知识库为空也能使用。

## 接入项目

1. 在 Multica 导入本仓库，或打包根目录的 `SKILL.md`、`references/` 和 `scripts/` 导入 ZIP。把 Skill 挂到项目 Agent。
2. 给运行环境配置业务仓库的读取权限。在 Agent Instructions 里列出仓库别名、职责、位置和各自的默认引用。已有单仓配置仍适用。以下为虚构示例。

```text
你负责 T-Box 项目，使用 repo-qa 回答问题。
power 负责电源状态，路径 /workspace/power，默认 main。
protocol 负责消息定义，路径 /workspace/protocol，默认 v2.1。
mqtt 负责网络重连，路径 /workspace/mqtt，默认 release/2.x。
项目导航为工作区知识库《T-Box 项目导航》。PM 指电源管理。
```

3. **首次接入时给 Agent 发一次初始化任务**。挂载 Skill 只提供指令，实际生成从 Agent 收到任务开始。可直接使用下面的消息。

> 首次接入 T-Box 项目，请初始化项目知识库。从全部已绑定仓库整理项目导航初稿，核对一条休眠到停止重连的跨仓流程。拟发布到当前工作区共享根目录，标题《T-Box 项目导航》。先展示草稿，等我确认。

## 从初稿到发布

Agent 会逐仓固定版本，查阅构建配置、源码、已有文档和相关历史，在对话里给出一篇 Markdown 初稿。包含仓库地图、核心流程及源码位置、平台差异、设计依据和待团队确认项。只有一部分仓库可用时，先整理可核实的部分。

审阅时重点核对业务背景、车型、配套版本和共享范围。可以先要求修改。确认最终内容和目标后，回复例如「确认把草稿 2 新建到上述共享目录」。工作区共享文档对工作区成员可见。

Agent 用运行环境已有的文档能力发布获批稿，回读核对，并返回链接或文档 ID 与修订号。同名文档会先核对，更新已有内容需确认目标和修改范围。离线或没有写权限时，初稿保留在对话中。每次发布均需单独确认。[完整发布流程](references/initialization.md)

## 日常问答

| 可以直接问 | Agent 如何查证 |
| --- | --- |
| 休眠后 MQTT 还会重连吗？ | 从 power 的发送条件追到 protocol 的消息定义，再查 mqtt 的注册、回调和定时器取消逻辑。 |
| QNX 和 Android 的行为一样吗？ | 核对各自构建目标、编译宏、产品配置和实际实现。 |
| 当时为什么要延迟休眠？ | 查项目决策、历史 Issue 和提交说明，区分设计意图与代码现状。 |
| 某个故障在这个版本修了吗？ | 查修复提交和目标版本代码，核对后续回退与移植。 |

回答按仓库注明提交 SHA、文件和行号，引用文档章节、修订号或 Issue 结论。各仓默认分支可能属于不同发布批次。缺少版本映射时会说明适用范围。若只能读到发送端，就只确认到消息发出这一环。

项目导航和术语可选。利用运行环境已有的只读能力查询工作区。知识库为空或无法访问时，继续查仓库文档、源码、测试和 Git 历史。日常提问不会触发初始化或自动更新知识库。

## 本地与内网环境

本地 Git 检出和已授权的内网仓库读取工具均可使用。完全离线时需提前备好相关提交和对象。可选的 Python 3.10+ 脚本用 Git 读取本地目录和构建文件线索，结果输出到终端，便于核对各仓版本。

```bash
python scripts/project_snapshot.py --repo power /workspace/power main --repo protocol /workspace/protocol v2.1 --repo mqtt /workspace/mqtt release/2.x
```

见 [Skill 入口](SKILL.md)、[项目范围与跨仓追踪](references/project-scope.md)、[源码与 Git 历史](references/source-tracing.md) 和 [知识库与 Issue 检索](references/knowledge-retrieval.md)。
