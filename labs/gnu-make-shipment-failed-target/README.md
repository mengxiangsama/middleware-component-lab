# GNU Make：生成发货报表失败时别留下“最新”的半成品

## 这个组件在项目中解决什么问题

用 Makefile 生成发货 CSV 时，脚本先写 2 件又因输入不全而退出。直接写目标文件会刷新时间戳；下一次同一输入重试，Make 可能判断目标已最新而跳过，实际上有 7 件。希望重试会重新生成，且不能给下游读到已经写坏的报表。

## 怎么使用

1. **可抛弃的构建产物**：在 GNU Makefile 中声明 `.DELETE_ON_ERROR:`。当 recipe 非零退出且目标文件在本次构建中发生变化时，Make 会尝试删除这个目标。该做法不会保留已经覆盖的旧内容。
2. **需要保留的已发布文件**：先在目标的同一目录创建临时文件，通过本轮生成和检查后才用一次重命名替换真正目标。遇失败删临时文件，旧版保持原样；下游发布编排仍须检查本轮 Make 退出码和数据版本。
3. 并发构建时单独加锁或确保一个写入者；不把原子可见性当成崩溃后刷盘保证。

写入方式示意（替换为项目自己的导出和验证命令，recipe 行以 TAB 开头）：

```make
report.csv: source.tsv
	@set -eu; tmp=$$(mktemp ./report.csv.XXXXXX); \
	trap 'rm -f -- "$$tmp"' EXIT; \
	./export-and-validate "$<" > "$$tmp"; \
	mv -- "$$tmp" "$@"
```

从仓库根目录运行，需 GNU Make、GNU 用户态工具、POSIX shell 和 Python 3：

```sh
python3 -B labs/gnu-make-shipment-failed-target/verify.py
```

实测 Debian 13 x86_64 / GNU Make 4.4.1 / CPython 3.12.16：三组初始均有旧文件（1 件），输入时间更新。默认失败后留下 2 件，重试退出 0 但跳过；`.DELETE_ON_ERROR` 清掉失败目标，重试写 7 件；临时文件方案失败保留 1 件，重试写 7 件。本例只用合成数据及本机单写入者，未验证断电、并发或挂载卷语义。

参考：[GNU Make Recipe Errors](https://www.gnu.org/software/make/manual/html_node/Errors.html) · [特殊目标](https://www.gnu.org/software/make/manual/html_node/Special-Targets.html) · [4.4.1 源码镜像](https://github.com/mirror/make/blob/4.4.1/src/commands.c)
