---
name: distill
description: 从 Remember 已采集的会话中整理有出处的任务交接与候选记忆，也可回查升级前的日志。
---

# 整理记忆

使用本项目的 remember skill 和 `.claude/remember/runtime/remember.py`。从本轮 hook 的 prompt_source 开始，用 recent 找到同会话的记录，必要时用 source 打开原文。针对用户明确指定的任务整理 goal、decision、progress 和 next。每项写入都引用具体记录和逐字摘录，沿用相同主题键完成更正。助手推测用 propose，用户明确表示长期采用时才确认长期偏好。

旧版用 legacy 列出已导入的档案，再用 source 按需读取。旧 Markdown 缺少结构化发言者信息，需要用户确认后才能把其中的推测写成当前偏好。新增或改过的旧文件可再次运行 migrate。v2 按文件内容导入，因此同一天可以处理多次。
