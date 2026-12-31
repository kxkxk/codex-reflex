# Reflex v0.1 · 整体设计

## 1. 目标

快速路径只读取用户已安装的本地规则，负责发现、执行和独立验收。学习路径通过已记录的行为发现候选，用固定验收条件比较新旧规则。两条路径都可以直接从命令行运行。普通 Codex 对话仍可能使用模型。

## 2. 通用引擎与个人数据

| 组件 | 责任 |
| --- | --- |
| `src/catalog.rs` | 读取本地清单，过滤排除项，匹配特征并按名称逐行展示 |
| `src/hooks.rs` | 接收宿主事件，按会话与轮次去重并记录触发机会 |
| `src/events.rs`、`src/import.rs` | 按用户声明的规则提取动作类别，增量归并历史输入 |
| `runtime/cli.py`、`runtime/protocol.py` | 加载明确选择的插件，组织动作、验收和回退 |
| `runtime/metrics.py`、`runtime/report.py` | 分开统计执行成败、触发质量、提醒和趋势 |
| `runtime/learning.py`、`runtime/recipes.py` | 搜索特征组合、留出集回放、按本地许可合成短程序 |
| `src/schema.sql`、`src/store.rs` | 用 SQLite 维护匿名记录、导入进度和策略版本 |

仓库和安装包只包含通用功能。用户代码目录按 `REFLEX_PLUGINS`、`$XDG_DATA_HOME/codex-reflex/plugins`、`~/.local/share/codex-reflex/plugins` 的顺序确定，只读其中一个目录。默认状态目录是 `~/.local/state/codex-reflex`，也可以设置 `XDG_STATE_HOME` 或 `REFLEX_HOME`。代码目录和数据目录应分离。

```text
<REFLEX_PLUGINS>/
├── <name>/
│   ├── match.toml
│   ├── run.py
│   ├── verify.py
│   └── … 可选的私有模块
├── _events.toml    可选的本地观察规则
└── _actions.py     可选的组合程序执行器
```

## 3. 清单与触发

`match.toml` 负责声明以下字段。一个目录对应一个反射，目录名必须与 `name` 相同。清单和代码均由本地用户管理。

| 字段 | 约定 |
| --- | --- |
| `name`、`version` | 名称使用小写英文字母、数字及短横线，版本为非空字符串 |
| `hint` | 命中后供调用方使用的简短提示 |
| `summary` | 可选的人类可读说明，默认使用 `hint`。列表会合并换行和多余空白 |
| `topics`、`exclude` | 主题和排除短语数组。先过滤否定、仅讨论和排除项 |
| `signals` | 1 至 12 组短语数组。每组命中任意一项即设置对应特征位 |
| `rules` | 非零整数掩码列表。单条掩码要求所有指定位都命中，任一规则成立即可 |
| `before` | 可选动作标签数组。同轮有相关上下文且此前未提示时，可在对应工具前补充提示 |

`reflex list` 默认输出对齐的名称、版本和说明。`reflex list --json` 保留原有字段 `name`、`version`、`hint`、`topics`、`exclude`、`signals`、`rules`。列举清单不执行插件，也不写入数据库。

## 4. 插件契约

`run.py` 提供 `Driver` 类与纯函数 `plan(context)`。`verify.py` 提供独立函数 `check(context, plan, observed)`。命令入口只在按名调用或 `do` 唯一命中后加载动作代码。

1. `Driver.configure(parser)` 声明参数，`Driver(args)` 构造实例，`mode` 标明执行模式。
2. `prepare()` 收集输入并核对前置条件。`plan(context)` 输出确定性决策。
3. `act(context, plan)` 执行明确授权的动作并返回观测值。插件自行限制副作用和超时。
4. `check` 验收失败时用 `protocol.require` 或 `protocol.Stop` 报告固定原因码。成功才调用 `commit(context, plan, observed)`。
5. 异常或取消进入 `abort()`，只撤销本次拥有的变更。回退失败标为 `unsafe` 并暂停。强制终止进程可能中断回退。

`do` 的文本只用于选择反射。参数单独传递。涉及实际写入的 `--apply` 选项需要按名直接调用。插件以当前用户身份运行，调用前需确认来源和权限。

## 5. 观察与学习

`_events.toml` 可定义多条 `[[event]]`，每条包含 `tool`、`tag` 和可选的 `args` 字符串数组。按声明顺序匹配工具名及要求出现的参数词。只记录固定标签，跳过无法识别的片段。未配置标签时历史导入会停止，避免把尚未识别的文件记为已处理。

`_actions.py` 可提供允许的标签集合 `OPS`、`Driver` 与 `verify`。只有显式生成或运行组合程序时才加载该模块。只有白名单中的两个不同动作可以组成程序。执行器不得将历史文本或程序文件当作 shell 命令。

执行记录和触发机会各自存储。系统按插件、版本和模式计算成功率，保留未知状态，分离预览与实际执行。规则晋升需要训练集和留出集同时改善，禁止改变动作或扩大本地权限。详见 [学习与反馈](docs/learning.md)。

## 6. 交付验收

- 空安装、多个反射、不同名称长度、换行说明、JSON 兼容、相对路径拒绝和工作目录隔离。
- 同轮去重、否定与歧义、手动反馈、历史增量处理、匿名数据检查。
- 窗口斜率、连续失败暂停、候选拒绝、显式晋升与撤回。
- 所有公共测试使用临时构造的数据，不要求用户拥有任何特定反射。
