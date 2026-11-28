# Remember

**在新开的 Claude Code 会话里，接着做上次的任务。** Remember 为每项任务维护一张交接单，收录目标、进度、决定和下一步。你说「继续作品集」时，助手加载对应交接单。问「这是我说的，还是你推测的」时，可以沿来源 ID 找到原话或助手的进度记录。

## 一键安装

在**你要使用 Remember 的项目目录**打开终端，运行这一条命令。

```sh
npx --yes https://codeload.github.com/Rinademao/remember-memory/tar.gz/refs/tags/v2.1.0
```

安装器自动使用当前目录，写入 Claude Code 钩子与项目 Skill。完成后，**在这个目录打开一个新的 Claude Code 会话**。同一条命令也可用来升级。

需要 Claude Code、Node.js 18+（含 npm）和带 SQLite 的 Python 3.9+。Windows 还需 Git Bash，安装器会依次尝试 `py -3` 和 `python`。`npx` 使用 GitHub 的固定版本包，安装用户无需登录 npm。

## 体验一次跨会话接续

| 会话 | 你可以这样说 | 可观察的结果 |
| --- | --- | --- |
| 第一个 | 「建立『作品集』任务，默认材料用中文。样例已经整理好，下次先跑盲测。演示编号用 AZURE-4107。」 | 助手保存任务目标、进度、下一步和决定。 |
| 第二个 | 「建立『网站』任务，下次先检查对比度。这条回复用英文。」 | 网站有独立交接单。英文仅对这一轮生效。 |
| 第三个 | 「继续作品集，上次做到哪了？」 | 恢复作品集的进度与下一步。若只说「继续」且有多个候选，助手会请你选择任务。 |
| 第四个 | 「作品集的演示编号改为 JADE-6824，旧编号作废。」 | 新编号用于之后的交接，旧编号留在变更历史里。 |
| 第五个 | 「继续作品集。给我当前编号，顺便找出当时讨论盲测的原话。」 | 助手可以加载新编号，再按关键词查找历史证据。 |

项目级偏好要明确说「整个项目以后默认用中文」。只想给一项任务设置偏好，可以说「这份作品集用中文」。这两种偏好可以同时存在，也可以随时更正。

## 会记什么

| 内容 | 怎么用 |
| --- | --- |
| **任务交接单** | 每项任务有独立的目标、状态、进度、下一步和当前决定。助手能根据任务名称与关键词找回活跃任务。 |
| **有作用域的偏好** | 本轮例外优先于任务偏好，任务偏好优先于项目默认。任务偏好有独立加载额度，较多的决定不会把它从交接单里挤掉。 |
| **有出处的决定** | 用户可以检查原话、变更版本和生效范围。确认的决定和偏好使用引文里的文字。推断可先保存为候选，待用户明确确认后再生效。 |
| **可查的原始记录** | 原始 JSONL 和工具结果增量保存在本地。即使一段对话没有被提炼，也可以按文字搜索，再打开对应来源。 |

模型调用 Remember Skill 提交目标、决定、偏好和进度。相应工具调用可能触发 Claude Code 的权限确认。写入失败时，这条变化不会进入未来的交接单。

## 记忆怎么进入下一轮

1. **启动会话**时，Remember 检查已登记日志有没有新增记录，并提供少量项目默认偏好。
2. **你发送消息**后，Remember 保存原话，按任务名称和关键词选择交接单。完整提到「API 网关」时，会优先匹配它。分别提到「API」和「API 网关」时，两项都会成为候选。
3. **助手执行任务**时，可以记下进度和下一步。改写已有字段需要当前版本 ID；两个会话同时修改同一条决定时，过期的更新会收到冲突提示。
4. **回复结束或退出会话**时，钩子按字节位置补采 JSONL。`Stop` 另存最终答复，覆盖答复尚未写入日志的情况。

每轮加载内容设有额度。超出额度时，钩子会标记内容已截断，完整交接单和偏好可以按需查询。关键词匹配适合有稳定标题的任务。换了一种说法而没有命中时，可以直接说任务名。

## 查交接单和出处

在已安装的项目目录运行下面的命令。Windows 找不到 `py` 时可换为 `python`。macOS 和 Linux 用 `python3`。

```sh
py -3 .claude/remember/runtime/remember.py list
py -3 .claude/remember/runtime/remember.py show "作品集" --history
py -3 .claude/remember/runtime/remember.py defaults --history
py -3 .claude/remember/runtime/remember.py search "盲测"
py -3 .claude/remember/runtime/remember.py source SOURCE_ID
py -3 .claude/remember/runtime/remember.py export "作品集"
py -3 .claude/remember/runtime/remember.py doctor
```

`search` 返回来源 ID、会话 ID、角色和摘录。可以加 `--session SESSION_ID` 限定会话，或用 `--limit` 调整返回条数。`source SOURCE_ID` 输出完整来源，加 `--meta` 查看元数据。`list` 的 `all` 包含已完成任务。`export` 输出可分享的 Markdown 交接单，请先核对其中的项目内容。

## 存储、迁移和备份

- **默认存储**位于 `.claude/memory/remember-v2/memory.sqlite3`。数据库记录原始对话、工具结果和记忆变更，安装器为该目录添加 Git 忽略规则。撤销偏好会停止将它作为当前值使用，原文与记录仍保留。本地数据库中的内容在注入上下文或由模型查询时会进入 Claude Code 会话。
- **自定义存储**可在安装前设置 `REMEMBER_DB_DIR`。相对路径按项目根目录解释，安装会记住这个设置。多个项目可以指定同一个父目录，Remember 会为每个项目创建各自的数据库子目录。
- **从 v1 升级**时，在原项目运行同一条安装命令。安装器会备份改写前的设置，将项目 `settings.json` 和 `settings.local.json` 中能识别的 v1 钩子替换为 v2 入口，并保留其他钩子。旧 `chatlog`、`_pending.md` 和 `atoms.md` 会导入为可回查的历史来源。
- **从 v2.0 的自定义目录升级**时，旧目录根部的数据库会保留。确认旧库只属于当前项目后，在新库采集新会话之前运行 `py -3 .claude/remember/runtime/remember.py migrate --adopt-unscoped-db`。之前多个项目共用过旧库时，先用旧库查证哪些记录属于哪个项目。默认存储路径上的 v2.0 数据可直接继续使用。

高级安装选项仍可在源码中使用 `python install.py --help` 查看。PowerShell 的 `install.ps1` 默认预览，传 `-ApplySettings` 会启用钩子。移动项目或 Python 解释器后，可在目标目录重新运行安装命令更新钩子路径。

## 验证与项目结构

- `runtime/store.py` 负责 SQLite、来源证据和版本写入。
- `runtime/recall.py` 负责任务匹配、偏好优先级和上下文额度。
- `runtime/remember.py` 提供钩子入口和 CLI。
- [Remember Skill](SKILL.md) 包含读写协议和完整命令，[Distill Skill](skills/distill/SKILL.md) 描述如何从历史来源补记忆。

```sh
python -m unittest discover -s tests -v
```

集成测试在临时项目运行安装器和钩子，覆盖跨会话任务切换、临时偏好、版本冲突、日志晚写、历史搜索和项目隔离。

`tests/compare.py` 还提供 Windows 上的 Claude Code 对照实验。分别运行 `python tests/compare.py native`、`python tests/compare.py v1`、`python tests/compare.py v2`。脚本需要可用的模型凭证，执行时产生模型用量。

2026-11-28 的一次合成场景验证使用 Claude Code 2.1.168 和模型别名 `haiku`。Remember v2 与原生记忆都在新会话中读到了更正后的 `JADE-6824`，v1 在这次实验中返回了旧编号。三组都找回了「下一步跑盲测」。该结果来自一次合成实验。

[MIT 许可证](LICENSE)
