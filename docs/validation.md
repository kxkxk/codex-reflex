# 验证通用引擎

在 Linux x86-64、Rust 1.85.1 和 Python 3.11 下验证。首次获取依赖后可以使用离线构建。测试使用独立的临时目录和虚构数据，既不要求个人反射，也不会写入日常统计库。

```bash
cargo fmt --check
cargo clippy --offline --locked --all-targets -- -D warnings
cargo test --offline --locked
cargo build --offline --release --locked
python3.11 -B -m unittest discover -s tests -v
bash tests/install.sh
```

- 命令行测试检查逐行对齐、JSON 字段兼容、空目录、缺失组件、错误参数及工作目录隔离。
- 安装测试使用独立前缀，检查重复安装、卸载保留历史以及同名文件保护。
- 反馈和学习测试使用独立会话，检查去重、按日归并、斜率、暂停、晋升和回滚。

`python3.11 -B scripts/benchmark.py --samples 500` 使用临时清单测试命中与未命中。每项预热十次，报告包含进程创建与标准输入输出的 P50 和 P95。`reflex stats` 中的执行延迟从插件准备开始，到验收或回退结束，两种口径分开使用。
