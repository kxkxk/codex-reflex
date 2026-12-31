# 在 Codex 里发现反射

运行 `./scripts/install.sh --with-skill` 后新开会话。入口默认安装到 `~/.local/bin/reflex`，Skill 位于 `${CODEX_HOME:-$HOME/.codex}/skills/codex-reflex`。`PREFIX` 可更改安装前缀。个人清单和代码由用户单独保存在本机，参见 [插件契约](../SPEC.md)。

`$codex-reflex` 会先查看已安装的反射。直接运行 CLI 时无需模型。普通聊天里的自动发现只返回提示，宿主仍可能使用模型。

## 可选 Hook

[配置示例](../examples/hooks.toml) 的三类事件可单独使用。配置中的命令路径应与实际安装位置一致。

| 事件 | 处理方式 |
| --- | --- |
| `UserPromptSubmit` | 过滤否定和方案讨论，记录匿名特征位，给出本地提示 |
| `PreToolUse` | 同一轮已有相关上下文但尚未提示时，按清单的 `before` 标签补充提示 |
| `PostToolUse` | 用本地 `_events.toml` 归类受支持的调用。退出状态未知时保留未知 |

这些 Hook 不批准工具请求，不改写命令，不直接执行插件。事件字段见 [Codex Hooks 文档](https://learn.chatgpt.com/docs/hooks)。

需要启用时，合并所选事件到用户 `config.toml`，保留原有配置，在 Codex 的 Hook 管理界面核对命令和信任状态。移除时只删除对应的 Reflex 事件块，再卸载入口。

测试时可以将 `REFLEX_HOME` 指向专用的绝对路径，目录权限为 `0700`。使用 `REFLEX_PLUGINS` 选择另一套可信反射。命中提示通过 `hookSpecificOutput.additionalContext` 传递，无关事件返回空对象，异常时不回显用户输入。
