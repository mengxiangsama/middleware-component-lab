# GNU findutils：发货分片失败时不发布半批报表

**解决什么问题：**承运商把分片落到同一个目录，文件名可能包含空格或换行，部分分片也可能校验失败。文件名不能按空白字符拆分，扫描失败、子命令失败或整批为空，都不能用临时结果替换已发布报表。

**怎么使用：**用 `find ... -print0` 和 `xargs -0 -r -n 1` 配对，每个完整路径作为一个参数。Bash 开启 `pipefail`，收到非零退出直接保留旧报表。工作者只写本次暂存文件；在两端都成功且通过非空门禁后才排序，并在同一文件系统中改名到正式文件。

1. 准备 Bash 和 GNU findutils。从仓库根目录运行 `bash labs/findutils-shipment-batch-gate/verify.sh`，脚本会自行创建隔离的测试目录。
2. 两个文件名分别含空格、换行，第三个文件件数为零。GNU xargs 返回 123，即使两个有效分片已写入暂存，正式文件仍是旧批次 1 件。目录缺失时关闭/开启 `pipefail` 得到 0/1；空目录同样不会覆盖旧报表。
3. 修正批次后看正式输出：两条单号保持文本 `000021`、`000022`，合计 7 件。

Debian 13 / Bash 5.2.37 / GNU findutils 4.10.0 实测。脚本用已交付且不会再写的本地测试目录，逐个执行，不用 `-P`，每个样本是一行简单的 `单号,件数`，不是完整 CSV 解析器。真实入库另核对清单、长度、重复和完整格式。改名用于发布边界，不宣称抗掉电持久化或跨文件系统原子。

[GNU xargs 项目手册（Debian 收录）](https://manpages.debian.org/trixie/findutils/xargs.1.en.html) · [Bash 管道](https://www.gnu.org/software/bash/manual/html_node/Pipelines.html) · [GNU findutils 源码发布](https://ftp.gnu.org/gnu/findutils/)
