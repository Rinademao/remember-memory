---
name: remember
description: Claude Code 跨会话持久记忆——L0 无损归档 + L1 原子注入 + 水位线/哈希双闸去重 + 自动催蒸 + 健康自检。
license: MIT
---

# Remember —— Claude Code 跨会话记忆系统（v2.1）

> 让 Agent 每次开场都记得发生过什么：对话永不丢、同一段永不归档两次、开场加载的是**蒸馏后的 L1** 和**最近一轮**，而不是堆一摞全文。

---

## 1. When to Read

**SessionStart 钩子自动加载记忆**（`load-last-chat.ps1`）。不需要手动读旧存档，除非：

- 钩子输出没出现在上下文里
- 用户说"不忘 / remember / 记忆还在吗"
- 需要更早上下文 → 查 `CHATLOG_INDEX.md`

**跳过**：一次性任务、纯调试、用户说"别读"。

---

## 2. 目录结构

```
<项目>/.claude/memory/
├── chatlog/
│   ├── _pending.md            # 活缓存
│   ├── _state.json            # 水位线
│   ├── CHATLOG_INDEX.md       # 全量索引
│   └── YYYYMMDD/HHmmss_auto.md
└── atoms/
    ├── atoms.md               # L1 原子记忆（开场注入）
    └── distill-meta.md        # 蒸馏游标 last_covered
```

| 约定 | 规则 |
|------|------|
| 日期目录 | `yyyyMMdd` |
| 归档文件 | `HHmmss_auto.md` |
| 编码 | UTF-8（PowerShell 脚本需带 BOM） |
| 索引路径 | 正斜杠 `/` |

---

## 3. 层位

| 层 | 是什么 | 进不进开场 |
|----|--------|------------|
| L0 chatlog | 全量原始对话 | 默认不（只存证） |
| L1 atoms | 蒸馏后的「以后还该记得」 | **是** |
| 上一轮 | 最近一条 User + Assistant | **是** |
| 自定义锚点/档案 | 重磅事件、长线身份 | 按需翻 |

**原子 ≠ 摘要**：摘要是那场聊了啥；atoms 是以后还该记得啥。

---

## 4. 配置

`remember.config.json`（钩子旁）：

| 字段 | 默认 | 作用 |
|------|------|------|
| `personaName` | `Assistant` | 存档署名 |
| `marker` | `【不忘】` | 注入块前缀 |
| `chatlogRoot` | 自动推导 | 存档目录覆盖 |
| `atomsFile` | `<memory>/atoms/atoms.md` | L1 路径 |
| `distillMetaFile` | `<memory>/atoms/distill-meta.md` | 蒸馏游标 |
| `distillKBThreshold` | `80` | 催蒸 KB 阈值 |
| `distillCountThreshold` | `12` | 催蒸档数阈值 |

环境变量：`REMEMBER_PERSONA`、`REMEMBER_MARKER`、`REMEMBER_CHATLOG_ROOT`、`REMEMBER_ATOMS_FILE`、`REMEMBER_DISTILL_META`。

---

## 5. 操作

### 写入（Stop）
每轮追加 `_pending.md`；超 512KB 自动归档。

### 归档（SessionStart / SessionEnd / 超阈值）
水位线 + 写盘前内容哈希双闸；重建 `CHATLOG_INDEX.md`。

### 读取（SessionStart `load-last-chat.ps1`）
1. **有 atoms.md** → 注入 L1 + 上一轮；若 `last_covered` 之后积压超阈值 → 注入【蒸馏】提醒
2. **无 atoms.md** → 退回注入最近 5 份去重存档

### 蒸馏（模型，skill `distill`）
SessionStart 催蒸或用户说"收记忆"时：读 L0 → 提原子 → 写 atoms + 更新 `last_covered`。

### 自检
- `check-memory.ps1`：存档/索引/水位线
- `check-atoms.ps1`：游标/积压/条数/来源

---

## 6. 平台集成

| 事件 | 钩子 | 作用 |
|------|------|------|
| SessionStart | `archive-pending.ps1` | 归档上次会话 |
| SessionStart | `load-last-chat.ps1` | 注入 L1 + 上一轮（或 last5 回退） |
| Stop | `auto-save.ps1` | 每轮落盘 |
| SessionEnd | `archive-pending.ps1` | 会话结束归档 |

完整配置见 `settings.example.json`。

---

## 7. 常见错误

| 错误 | 修法 |
|------|------|
| 重复归档 | v2 水位线 + 哈希双闸已处理 |
| 开场太重 | 用 L1 atoms 路径，别长期依赖 last5 |
| 蒸馏游标漏写 | 蒸完必须更新 `last_covered` |
| 说"我读了你的记录" | 别说，直接回应 |

---

## 8. 自检

> 需要这份上下文吗，还是只是求全？  
> 用户一年后回看，能不能拿到一字不差的对话？  
> 说"我读了你的记录"之前——STOP，直接回应。
