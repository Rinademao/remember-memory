# Remember —— Claude Code 跨会话持久记忆系统

无损、防重复、跨会话的 Claude Code 记忆。L0 全量落盘永不改写；L1 把「以后还该记得的」蒸成原子，新会话开场自动注入——让 Agent 一开场就带上下文，而不是堆一摞全文。

## 功能特性

- **写直通日志** —— 每轮对话先写入活缓存，崩溃最多丢一轮
- **双层防重复** —— 水位线拦「已归档消息再进缓存」，写盘前内容哈希兜底，杜绝孪生存档
- **L0 无损存档** —— 全文保留，永不总结、永不改写、永不自动删除
- **L1 原子记忆** —— 开场注入 `atoms.md`（persona/episodic）+ 最近一轮对话
- **自动催蒸** —— `last_covered` 游标之后积压超阈值时，SessionStart 提醒模型跑 distill
- **全量索引** —— 每次归档后从磁盘重建 `CHATLOG_INDEX.md`
- **健康自检** —— `check-memory.ps1`（存档）+ `check-atoms.ps1`（L1）

## 架构

```
L0  chatlog/     原始对话（全量、不改写）
      │  distill skill（模型蒸馏）
      ▼
L1  atoms/       原子记忆（仍流动 / 高频复用）
      │
      ▼
SessionStart 注入：atoms + 上一轮 (+ 积压时的蒸馏提醒)
```

**原子 ≠ 对话摘要**：摘要是「那场聊了啥」；atoms 是「以后还该记得啥」。

无 atoms 时自动回退到 v2 行为：注入最近 5 份去重存档。

## 环境要求

- Claude Code
- Windows PowerShell 5.1+ 或 PowerShell 7
- npx 安装需要 Node.js 18+（仅安装时）
- 零运行时依赖、无需 API Key

## 工作原理

```
聊天轮次 ──▶ Stop（auto-save.ps1）──▶ _pending.md
                                            │
会话结束 / 超 512KB ──────────────────────▶ archive-pending.ps1
                                            │
                               水位线 + 内容哈希双闸去重
                                            │
                         YYYYMMDD/HHmmss_auto.md + CHATLOG_INDEX.md
                                            │
新会话开场 ──▶ load-last-chat.ps1
                    ├─ 有 atoms.md → 注入 L1 + 上一轮 (+ 催蒸)
                    └─ 无 atoms.md → 回退注入最近 5 份存档
```

## 安装

### 直接让 Agent 装（推荐）

```
帮我安装这个 skill：https://github.com/Rinademao/remember-memory
```

或在项目里：

```
npx -y remember-memory -p "你的助手名"
```

或克隆后：

```powershell
.\install.ps1 -ProjectDir <项目路径> -PersonaName "你的助手名" -ApplySettings
```

安装器会复制钩子、`remember` / `distill` 两个 skill、创建 `memory/atoms/`，并合并 settings（先备份）。

## 配置

`remember.config.json`（钩子旁）：

```json
{
  "personaName": "Assistant",
  "marker": "【不忘】",
  "chatlogRoot": null,
  "atomsFile": null,
  "distillMetaFile": null,
  "distillKBThreshold": 80,
  "distillCountThreshold": 12
}
```

| 字段 | 默认 | 作用 |
|------|------|------|
| `personaName` | `Assistant` | 存档署名 |
| `marker` | `【不忘】` | 注入块前缀 |
| `chatlogRoot` | 自动推导 | 存档目录覆盖 |
| `atomsFile` | `<memory>/atoms/atoms.md` | L1 路径 |
| `distillMetaFile` | `<memory>/atoms/distill-meta.md` | 蒸馏游标 |
| `distillKBThreshold` | `80` | 催蒸 KB 阈值 |
| `distillCountThreshold` | `12` | 催蒸档数阈值 |

环境变量：`REMEMBER_PERSONA` / `REMEMBER_MARKER` / `REMEMBER_CHATLOG_ROOT` / `REMEMBER_ATOMS_FILE` / `REMEMBER_DISTILL_META`。

## 使用

- 开场自动注入，无需操作
- 说 **"蒸馏 / 收记忆 / distill"** 手动蒸 L1
- 积压够量时 SessionStart 会自动催蒸
- `check-memory.ps1` / `check-atoms.ps1` 体检
- `distill-meta.md` 里维护 `last_covered: YYYYMMDD`

### atoms 容量约定

| 类型 | 目标 | 硬上限 |
|------|------|--------|
| persona | 8–15 | ~20 |
| episodic | 5–10 | ~15 |

episodic 约 14 天不再出现则下沉/删除；大事件进自定义锚点层，不占 L1。

## 目录结构

```
remember-memory/
├── SKILL.md                      # remember skill
├── skills/distill/SKILL.md       # L1 蒸馏 skill
├── hooks/
│   ├── remember-common.ps1       # 公共函数 + 配置
│   ├── auto-save.ps1             # Stop：写活缓存
│   ├── archive-pending.ps1       # SessionStart/End：归档
│   ├── load-last-chat.ps1        # SessionStart：注入 L1/last5
│   ├── check-memory.ps1          # L0 体检
│   └── check-atoms.ps1           # L1 体检
├── settings.example.json
├── remember.config.example.json
├── install.ps1
└── LICENSE
```

## 已知限制

- 哈希对正文字节级精确；手工改空白会被视为不同
- 索引摘要是每条存档的第一条用户消息
- 不做语义检索——刻意保持全文保真
- L1 由模型蒸馏，质量依赖 distill skill 与游标是否及时更新

## 协议

MIT
