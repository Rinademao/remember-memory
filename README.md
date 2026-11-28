# Remember

**在 Claude Code 的新会话里接着做同一件事。** Remember 为每项任务保存一张交接单，记录目标、决定、进度和下一步。用户开口后，它按任务名和主题词找回相关内容。每个字段都能追到用户原话或助手留下的进度记录。

例如，周一你整理了两组作品集样例，周二切去修网站。周三说「继续作品集」，助手可以接着跑盲测。如果只说「继续」，而新会话里有两项活跃任务，助手会拿到两个任务名供你选择。

## 安装

需要 Claude Code、带 SQLite 的 Python 3.9+。Windows 的 hook 使用 Git Bash。运行时使用 Python 标准库。记忆数据库存放在本地，只有注入的上下文和模型按需读取的来源会进入 Claude Code 会话。

```powershell
git clone https://github.com/Rinademao/remember-memory.git
py -3 .\remember-memory\install.py --dir "D:\你的项目"
```

Windows 找不到 `py` 时可用 `python`。macOS/Linux 用 `python3 ./remember-memory/install.py --dir /path/to/project`。有 Node.js 的环境也可以从源码运行 `node bin/install.js -d <项目目录>`。安装后重开目标项目的 Claude Code 会话。

使用 PowerShell 安装入口时，运行 `.\remember-memory\install.ps1 -ProjectDir "D:\你的项目" -ApplySettings` 启用钩子。省略 `-ApplySettings` 会复制运行时并预览钩子配置。

安装器把四个钩子合并进项目的 `.claude/settings.local.json`，保留已有的其他钩子和权限配置。改写前的文件备份在 `.claude/remember/backups/`。使用 `--no-settings` 可以先复制运行时并查看钩子配置。移动项目或 Python 解释器后，重跑安装器更新路径。

## 试一遍

1. 在一个会话里说「建立任务『作品集』。两组样例已整理好，下次先跑盲测。以后这个项目的材料默认用中文」。
2. 另开会话说「建立任务『网站』，下一步检查对比度。这次回复用英文」。
3. 再开会话说「继续作品集，上次做到哪里了？」。助手收到作品集交接单和项目默认语言。你可以接着问「这条是我说的，还是你推测的？给我原话」。
4. 试试「作品集改为先做用户访谈」。更正后的值会取代旧值，历史仍可查询。

长期记忆的形成依赖当前 Claude 模型使用项目的 remember skill 和本地 CLI。Claude Code 请求工具权限时，可查看具体写入动作。没有完成提交的更新不会出现在下一份交接单中。

## 记忆如何工作

| 时机 | 系统行为 |
| --- | --- |
| SessionStart | 补采已登记会话中断后写入的完整记录，只携带少量项目默认偏好。 |
| UserPromptSubmit | 保存本轮原话作为证据。按名称和关键词匹配活跃任务，有唯一匹配时提供交接单，多项匹配时提供候选。 |
| 任务执行期间 | 模型引用来源并提交更新。用户偏好和决定需要用户来源。助手可记录进度与下一步，推测单独标记为候选。 |
| Stop / SessionEnd | 按每条会话日志的字节位置增量归档，保留 JSONL 原始记录及工具块。Stop 另存最终答复，覆盖答复尚未刷入日志的时序差异。 |

每条记忆带有作用域。项目默认、特定任务和本轮例外可以共用同一个字段键，例如 `preference.language`。更具体的作用域优先。本轮例外随下一条用户输入失效。候选记录只供检查，开场及自动任务恢复只使用当前确认值。

数据库使用 SQLite 事务和 WAL。修改已有字段时必须提交旧版本 ID，两个会话同时改同一个决定时，过期的更新会收到冲突提示。任务选择使用名称、英文词和中文相邻字匹配。用户完整提到「API 网关」时，优先匹配这项任务。单独提到「API」和「API 网关」时，两项都作为候选。插问未命中任务时，后续说「继续」还能接上同一会话里最近一次明确匹配的任务。主题换了说法时可以直接指定任务名。

## 查看交接与出处

以下命令在**已安装的项目根目录**执行。macOS/Linux 将 `py -3` 换为 `python3`。

```powershell
py -3 .claude/remember/runtime/remember.py list
py -3 .claude/remember/runtime/remember.py show "作品集" --history
py -3 .claude/remember/runtime/remember.py defaults --history
py -3 .claude/remember/runtime/remember.py source <来源ID>
py -3 .claude/remember/runtime/remember.py source <来源ID> --meta
py -3 .claude/remember/runtime/remember.py export "作品集"
py -3 .claude/remember/runtime/remember.py doctor
```

`export` 输出 Markdown。数据库默认位于 `.claude/memory/remember-v2/memory.sqlite3`，包含原话和工具记录，安装器为数据库目录添加 Git 忽略规则。项目内的“全局”偏好只对该项目生效。可用 `REMEMBER_DB_DIR` 指定其他数据库目录。撤销记忆会停止自动使用该值，原始证据与变更历史仍保存在本地。

## 从 v1 升级

在原项目重跑安装器即可。安装器识别 v1 的归档、加载与保存钩子，并用 v2 入口替换。旧版 `chatlog`、`_pending.md` 和 `atoms.md` 作为历史来源导入。旧文件保留原位；既有 `chatlogRoot`、`atomsFile` 与对应环境变量会用于定位来源。旧 Markdown 中的角色和作用域不完整，导入后可让助手回查，再按用户确认的范围写入任务或偏好。

```powershell
py -3 .claude/remember/runtime/remember.py legacy
py -3 .claude/remember/runtime/remember.py migrate
```

迁移按路径和内容识别记录，同日新增归档也会导入。升级前已丢失的工具内容或 Markdown 正文无法从旧存档重建。

## 验证

在源码仓库运行离线集成测试。它在临时项目中运行真实安装器和钩子脚本，覆盖多任务切换与歧义、本轮偏好、决定更正与撤销、原始字节保留、延迟写入、并发重放、事务回滚和 v1 升级。

```sh
python -m unittest discover -s tests -v
```

`tests/compare.py` 提供可选的真实 Claude Code 对照实验。Windows 上分别运行 `python tests/compare.py native`、`python tests/compare.py v1` 和 `python tests/compare.py v2`。每组在临时项目中使用同一组 6 次独立会话，验证任务接续、一次性语言例外和决定更正。脚本使用隔离的 Claude 配置目录，需要环境中可用的模型凭证；调用会产生模型用量。默认模型别名为 `haiku`，可通过 `--model` 和 `--cap` 设置模型及单次预算。

### 一次实际跑测

2026-11-28 在 Windows、Claude Code 2.1.168、模型别名 `haiku` 下运行。每组有两项任务、六个独立会话。下表依据实际回答人工核对，脚本附带的关键词检查用于初筛。

| 观察点 | 原生记忆 | Remember v1.1 | Remember v2 |
| --- | --- | --- | --- |
| 切回 Atlas 后说出下一步 | 跑盲测 | 跑盲测 | 跑盲测 |
| Beacon 的临时英文回复结束后，再询问材料语言 | 中文，并提示可以另设 | 询问 Beacon 是否也默认中文 | 中文，说明项目默认与本轮例外 |
| 更正演示编号后，在新会话只问有效编号 | JADE-6824 | AZURE-4107（旧值） | JADE-6824 |

v1 首次运行在第三轮触及单次预算上限，上表使用同一预算下完整重跑的回答。“这个项目”可以指工作目录或作品集，语言一项记录回答差异。原生记忆在这组样例里也接对了任务和编号。这是一次合成场景验证，真实用户的返工轮数和长期效果仍需测量。

[写入协议与字段示例](SKILL.md) · [MIT 许可证](LICENSE)
