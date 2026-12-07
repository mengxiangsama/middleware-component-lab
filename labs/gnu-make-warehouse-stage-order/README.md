# GNU Make 顺序依赖：同目录多出一份文件，不重做发货清单

## 这个组件在项目中解决什么问题

仓库用 GNU Make 从每日库存 CSV 生成发货清单，多份报表共用 staging 目录。如果目录和输入 CSV 都是普通依赖，旁边落一份无关文件也会刷新目录时间戳，导致已生成的清单重复构建。期望是先自动创建缺失的目录，只在清单缺失或真实业务输入变新时重建。

## 怎么使用

1. 使用 GNU Make，把数据输入和生成脚本列为普通依赖，把只用于保证存在的输出目录写在 `|` 右边。需要先准备的目录与真正影响结果的输入不要混在一起。
2. 用 [最小 Makefile](Makefile) 的 `stage/strict.csv: orders.csv | stage`。目录规则负责 `mkdir -p`；示例用 cp 代表生成。生产中把命令替换为自己的导出器，若其源码或参数文件影响结果，也列在竖线左边。此处的增量判断仍依赖时间戳，不替代制品完整性校验。
3. 已有 GNU Make 和 Python 3 即可运行验证。测试为目录与文件设定可重复时间戳，不依赖 sleep。用 `make -q` 区分已是最新（0）与需要重建（1），其他退出错误不要被当作需要生成。

```sh
python3 -B labs/gnu-make-warehouse-stage-order/verify.py
```

Debian 13 x86_64 / GNU Make 4.4.1 / CPython 3.12.16：首次两份清单均生成，件数 8；只写入旁边文件时正确写法不重跑，普通依赖多跑一次，两份件数仍 8；输入改为 0 后两份都重跑且文件实读 0。仅验证规则和时间戳，不覆盖发布并发、原子写入或远端文件系统。临时输入、输出和调用记录自动清理。

[GNU Make 官方手册：Types of Prerequisites](https://www.gnu.org/software/make/manual/html_node/Prerequisite-Types.html) · [官方测试镜像](https://github.com/mirror/make/blob/master/tests/scripts/features/order_only)
