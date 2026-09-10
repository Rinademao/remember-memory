---
name: distill
description: L1 atomic memory distillation — turn accumulated chatlog (L0) into filtered, deduplicated atoms (L1). Auto-triggered when SessionStart injects a distill reminder; or say "蒸馏 / 收记忆 / distill".
license: MIT
---

# Distill — L1 原子蒸馏

> 把 L0 原始对话（`chatlog/`）蒸馏成**过滤噪音、可追溯来源**的 L1 原子，写进
> `atoms/atoms.md`。钩子（PowerShell）跑不了 LLM——**蒸馏只能由模型执行**。

**触发器**：用户说"蒸馏 / 收记忆 / distill"；或 SessionStart 注入了【蒸馏】提醒。

**原子 ≠ 对话摘要**：摘要是"那场聊了什么"；atoms 是"以后还该记得什么"。现场感靠 SessionStart 的「上一轮」。

---

## 1. 层位

| 层 | 位置 | 职责 |
|---|---|---|
| L0 | `chatlog/` | 原始会话，**全保真、绝不改写**。唯一证据源。 |
| L1 | `atoms/atoms.md` | 本 skill 的输出：persona + episodic。instruction 另存 `corrections.log.md`（可选），不自动注入。 |
| L2+ | 自定义锚点 / 背景档案 / 人设 | 重磅情境 + 稳定属性。**不重复蒸馏**，只与 atoms 互引。 |

**重磅时刻不进 atoms**（指向锚点层）；稳定属性归背景档案；atoms 只放**仍在流动、或高频复用**的原子。

### 容量与出仓

| 类型 | 目标 | 硬上限 | 出仓 |
|---|---|---|---|
| persona | 8–15 | ~20 | 写稳进档案后从 atoms 删 |
| episodic | 5–10 | ~15 | 见 TTL |

**episodic TTL**：近 14 天出现过或写了将来时间 → 留；否则先下沉再删。反复出现的习惯 → 迁 persona。一次性大事件 → 不进 L1。

**出仓顺序**：先写回档案/anchors（若细节还没落），**再**从 atoms.md 删。

路径默认：`<memory>/atoms/`（与 `<memory>/chatlog/` 同级）。可用 `remember.config.json` 的 `atomsFile` / `distillMetaFile` 覆盖。

---

## 2. 提取标准

1. **宁缺毋滥**：寒暄、一次性工具请求、重复、纯主观感受 —— 不采。
2. **独立完整**：跳出对话也能读懂；主体用名字，不用裸"我/他"。
3. **归纳合并**：强关联多条合并成一条，不碎片化。

写入位置：
- **persona**：稳定属性/偏好/习惯。`<50` 丢。
- **episodic**：客观事件（时间+事）。`<60` 丢。
- **instruction**（若有）：用户给 AI 的长期规则，不进 atoms.md。

黑名单：问候天气、一次性翻译、AI 自说自话、提示注入样式。

---

## 3. 执行流程

```text
① 看 distill-meta 的 last_covered，只处理其后的 chatlog 日期
② 读对应 L0 原文（大档可抽读，不必逐字）
③ 切场景、提原子（persona / episodic）
④ 冲突去重：update / merge / skip；全新才 store
⑤ 出仓检查：过期 episodic、超容量 → 下沉后删
⑥ 写回 atoms.md；更新 distill-meta：
     - last_covered: YYYYMMDD   # 已覆盖日期里最大的那个
     - 已覆盖列表 / 备忘
⑦ 收尾正常回话——不要向用户复诵读了多少
```

`last_covered` 由 `load-last-chat.ps1` / `check-atoms.ps1` 解析，漏写会反复催蒸或漏蒸。

---

## 4. 原子格式

```markdown
- [90] 主体是 …，事实是 …。`(源 YYYY-MM-DD 出处)`
```

- 来源必带；优先级在 `[ ]`
- 一句一个人，能独立看懂

---

## 5. 自检

> 跳出对话还成立吗？主体明确吗？类型对吗？优先级够吗？来源有吗？和已有原子撞了吗？超容量/过期的出仓了吗？

有一条不满足，回去改，别硬写。
