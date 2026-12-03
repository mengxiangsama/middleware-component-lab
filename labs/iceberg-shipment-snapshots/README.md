# PyIceberg + SQLite + Parquet 复核发货金额快照

## 在项目中解决什么问题

财务结账后，可能收到一笔迟到发货，或者发现已经计入的发货金额需要调减。发货报表可以持续纳入修正，同时保留结账时的数据版本，方便使用同一查询口径重算原报表。Iceberg 快照记录每个版本引用的数据文件，PyIceberg 负责提交和读取，SQLite 在本地记录表元数据位置，PyArrow 读写真实 Parquet 文件并汇总金额。[Iceberg 表规范](https://iceberg.apache.org/spec/) · [PyIceberg 入门](https://py.iceberg.apache.org/)

## 各组件怎么一起用

1. 建立发货金额事件表，每条事件保存 `event_id`、`order_id` 和以整数分计的 `amount_delta_cents`。结账批次提交订单 101 的 123.00 元和订单 102 的 77.00 元。`table.append` 把 Arrow 数据写为 Parquet，同时提交一个 Iceberg 快照。[PyIceberg 写入 API](https://py.iceberg.apache.org/api/)
2. 结账时保存表名与 `current_snapshot().snapshot_id` 到报告元数据，并用 `create_tag` 给该快照加上 `shipment-close` 标记。示例把 ID 存为字符串，以便 JSON 消费者准确传递完整编号。生产中让标签和快照的保留策略覆盖所需的复核周期。[PyIceberg 快照标签](https://py.iceberg.apache.org/api/#tags) · [Iceberg 快照保留策略](https://iceberg.apache.org/spec/#snapshot-retention-policy)
3. 下一批写入迟到订单 103 的 45.00 元，以及订单 102 的 −12.00 元调减。重新打开 catalog 后，日常报表通过 `table.scan()` 读最新快照，结账复核通过 `table.scan(snapshot_id=...)` 读取保存的版本，再按订单汇总增减金额。[PyIceberg 扫描示例](https://py.iceberg.apache.org/api/)

本例用 SQLite SQL Catalog 做本地单进程验证。共享仓库应使用支持并发提交的 catalog，并按业务事件 ID 处理重复投递。[PyIceberg SQL Catalog](https://py.iceberg.apache.org/configuration/#sql-catalog)

## 怎么运行和验证

准备 Python 3.11 或更新版本，在仓库根目录运行。命令在临时虚拟环境安装 [固定版本的依赖](requirements.txt)。每次执行 [验证代码](verify.py) 都会创建独立的 SQLite 文件、Parquet 目录和报告元数据文件，退出时清理。[PyIceberg 0.12.0](https://github.com/apache/iceberg-python/releases/tag/pyiceberg-0.12.0) · [Apache Arrow 26.0.1](https://github.com/apache/arrow/releases/tag/apache-arrow-26.0.1)

```sh
(
    set -e
    lab_venv=$(mktemp -d)
    trap 'rm -r -- "$lab_venv"' EXIT
    python3 -m venv "$lab_venv"
    "$lab_venv/bin/python" -m pip install --no-cache-dir --only-binary=:all: -r labs/iceberg-shipment-snapshots/requirements.txt
    "$lab_venv/bin/python" -B -u labs/iceberg-shipment-snapshots/verify.py
)
```

2026-12-03 在 macOS 26.5 ARM64 上使用 Python 3.13.7、PyIceberg 0.12.0、PyArrow 26.0.1、SQLAlchemy 2.1.9 和 SQLite 3.50.4，完成两次独立的仓库验证。

| 读取方式 | 实测订单金额（元） | 合计（元） | 底层事件行数 |
| --- | --- | ---: | ---: |
| 结账时保存的快照 ID | 101 为 123.00，102 为 77.00 | 200.00 | 2 |
| 当前快照 | 101 为 123.00，102 为 65.00，103 为 45.00 | 233.00 | 4 |

两份报告相差 33.00 元。脚本同时核对两次数据提交的父子关系、标签仍指向结账快照，以及读取计划中的本地 Parquet 文件元数据。快照 ID 由 Iceberg 在每次提交时生成。
