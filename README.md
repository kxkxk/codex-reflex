# Codex Reflex · 反射

把重复行为提炼成可执行、可验收、可改进的小程序。Reflex 在本机匹配请求、执行已安装的插件、统计成败并离线比较候选规则。直接运行 CLI 无需 LLM、API 密钥或后台服务。

**这个仓库只发布通用引擎。** 反射实现、触发清单、动作映射、学习结果和使用记录各自保存在用户目录。首次安装默认没有反射。

[整体设计](SPEC.md) · [接入 Codex](docs/codex.md) · [学习与反馈](docs/learning.md) · [运行验证](docs/validation.md)

## 快速开始

Linux x86-64 需要 Rust 1.85 及以上、C 编译器和 `python3.11`。SQLite 已内置于原生入口，Python 部分使用标准库。

```bash
git clone https://github.com/kxkxk/codex-reflex.git
cd codex-reflex
cargo build --release --locked
./scripts/install.sh --with-skill
export PATH="$HOME/.local/bin:$PATH"
reflex list
reflex report
```

`reflex list` 按名称排序，每个反射一行，显示名称、版本和简短说明。`reflex list --json` 提供机器可读的清单数组。没有反射时，JSON 输出为 `[]`。

安装脚本复制通用程序并建立命令链接。省略 `--with-skill` 可只安装 CLI。`./scripts/install.sh --remove` 移除本安装管理的链接，保留本地反射、运行库和记录。脚本不修改 Codex 全局配置。

## 工作原理

```mermaid
flowchart LR
    A[命令行] --> C[规则匹配]
    B[Codex 事件] --> C
    C --> D[提示适用反射]
    C -->|明确调用| E[本地动作]
    E --> F[独立验收]
    F --> G[结果或回退]
    C --> H[(本地记录)]
    F --> H
    H --> I[统计与候选搜索]
    I --> J[留出集回放]
    J -->|显式晋升| C
```

## 使用本地反射

默认清单目录为 `~/.local/share/codex-reflex/plugins/`。使用 `REFLEX_PLUGINS` 指定其他绝对路径，使用 `REFLEX_HOME` 隔离统计库。引擎不搜索当前工作目录。插件是可执行的本地代码，只安装自己信任的内容。

| 命令 | 用途 |
| --- | --- |
| `reflex list`、`reflex list --json` | 逐行查看或导出清单 |
| `reflex match TEXT` | 按本地条件匹配，不执行动作 |
| `reflex PLUGIN --help` | 查看某个反射的调用参数 |
| `reflex do TEXT [ARGS...]` | 由文本选择唯一反射，参数独立传递 |
| `reflex report`、`reflex report --day YYYY-MM-DD` | 查看全量或指定日期的 Markdown 报告 |
| `reflex stats --daily`、`reflex recent` | 查看按日指标或最近的触发机会 |
| `reflex feedback PLUGIN reminded --new` | 补记一次未被 Hook 观测到的真实提醒 |
| `reflex ingest PATH`、`reflex learn` | 按本机配置提取标签，发现重复行为和退化 |
| `reflex evolve PLUGIN` | 离线比较候选规则 |
| `reflex evolve PLUGIN --promote`、`reflex rollback PLUGIN` | 显式切换合格规则，或回到上一版 |

用户提醒后才做对时，漏触发与执行成功分别计数。未标注的样本保留未知。没有可靠结果的历史命令不能被当作成功执行。
