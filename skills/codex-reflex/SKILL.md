---
name: codex-reflex
description: 用户要求使用本地反射、查看已安装能力、分析重复操作或处理反射退化时，调用 reflex CLI。只有本机已安装且本轮指令允许的反射才能执行。
---

# Codex Reflex

用 `command -v reflex` 定位入口。`reflex list` 逐行显示可用反射，`reflex list --json` 返回机器可读清单。空列表表示尚未配置本地反射。不要假定任何特定插件存在。

- 用户明确指定插件时先核对 `reflex PLUGIN --help`。需要匹配意图时，用 `reflex match TEXT`，只传递无敏感信息的任务摘要。Hook 已给出提示时可直接复用。
- 将任务参数独立传递给选定的本地插件，遵守本轮授权和排除项。仅讨论、存在歧义或缺少参数时不执行动作。验收失败时报告实际结果，`unsafe` 需要先核实环境。
- `reflex report` 展示成败和触发质量。`reflex recent` 列出匿名机会。用 `reflex feedback PLUGIN reminded --id ID` 标记真实提醒。确认没有对应事件时才用 `--new` 补记。
- `reflex learn` 查看候选与退化。`reflex evolve PLUGIN` 只做回放，明确要求切换时才用 `--promote`。撤回使用 `reflex rollback PLUGIN`。
- 明确要求导入历史时才处理指定的本机来源。个人反射、样本和学习产物保留在本机。
