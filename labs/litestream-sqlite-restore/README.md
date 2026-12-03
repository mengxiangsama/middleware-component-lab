# Litestream 从文件副本恢复 SQLite 发货订单

门店或单机服务把发货订单存入本机 SQLite。设备重装或原数据库文件损坏后，需要在新路径恢复已经复制的订单及状态。业务进程继续用 SQLite 提交事务，Litestream 把数据库快照和后续变化复制到独立目录，恢复命令用该副本重建数据库。

| 组件 | 在项目中的分工 |
| --- | --- |
| SQLite | 按事务保存订单、金额和发货状态。WAL 模式允许 SQLite 从主文件和 WAL 一起读取最新已提交数据。 |
| Litestream | 把 SQLite 快照与后续变更同步到文件副本。恢复时从副本文件写入一个新 SQLite 数据库。 |

## 接入步骤

1. 在应用数据库初始化时启用 `PRAGMA journal_mode = WAL`，把每次发货状态更新放在事务里。实验写连接使用 `synchronous=FULL`。在 macOS 上还启用 `fullfsync`，让 SQLite 对支持的同步操作使用 `F_FULLFSYNC`。[SQLite WAL](https://www.sqlite.org/wal.html) · [SQLite fullfsync](https://www.sqlite.org/pragma.html#pragma_fullfsync)
2. 把副本目录放在原数据库目录之外。需要抵御主盘故障时，为副本使用独立磁盘或对象存储。下面第一条命令用于持续复制，恢复演练可以运行第二条命令写到全新路径。[Litestream 文件复制配置](https://litestream.io/guides/file/)
3. 恢复后执行 `PRAGMA integrity_check`，再比对订单主键、状态和金额。确认恢复数据满足业务要求后，再将应用连接切换到恢复库。

```sh
litestream replicate /path/to/primary/orders.sqlite file:///path/to/replica
litestream restore -o /path/to/recovery/orders.sqlite file:///path/to/replica
```

## 运行与验证

准备 Python 3.8+（包含 `sqlite3` 模块）和对应平台的 Litestream v0.5.19。下面是在 macOS ARM64 下载及校验的命令。[官方发行版](https://github.com/benbjohnson/litestream/releases/tag/v0.5.19)

```sh
release=https://github.com/benbjohnson/litestream/releases/download/v0.5.19
archive=litestream-0.5.19-darwin-arm64.tar.gz
curl -fLO "$release/$archive" &&
curl -fLO "$release/checksums.txt" &&
awk -v name="$archive" '$2 == name' checksums.txt | shasum -a 256 -c - &&
tar -xzf "$archive" &&
./litestream version
```

从仓库根目录运行。已将可执行文件加入 `PATH` 时可以省略 `--litestream`。

```sh
python3 labs/litestream-sqlite-restore/verify.py --litestream /path/to/litestream
```

实验把主库和 WAL、副本、恢复库分别放在临时目录下的 `primary/`、`replica/`、`recovery/`。第一轮创建快照后恢复到 `initial.sqlite`。实验关闭写连接的自动 checkpoint。第二轮写入发货事务和一次回滚，确认新提交可通过 SQLite 查询、主库文件哈希保持不变且 WAL 有内容。再用 `replicate -once` 同步，把原库目录移开，从副本恢复到 `latest.sqlite`。脚本等待每次复制命令完成，并清理本次临时目录。

| 阶段 | 实测订单 |
| --- | --- |
| 首次恢复 `initial.sqlite` | 101 为 `PAID`（1200 分），102 为 `PENDING`（800 分） |
| 移开原库目录后恢复 `latest.sqlite` | 101 为 `SHIPPED`（1200 分），102 仍为 `PENDING`，新增 103 为 `PACKED`（500 分） |
| 回滚和恢复后校验 | 回滚的 101 `CANCELLED` 状态及 104 均未进入恢复结果，两次 `integrity_check` 都返回 `ok` |

2026-12-03 在 macOS ARM64 上以 Litestream v0.5.19 和 SQLite 3.50.4 实测。实际可恢复范围取决于已经同步到副本的提交。实验用两次有明确完成点的单次复制验证恢复流程，持续复制时可通过副本状态和定期恢复演练核对延迟。

## 官方资料

- [Litestream replicate 与单次复制](https://litestream.io/reference/replicate/#run-once-mode) · [Litestream restore](https://litestream.io/reference/restore/)
- [SQLite WAL checkpoint](https://www.sqlite.org/pragma.html#pragma_wal_checkpoint) · [SQLite integrity_check](https://www.sqlite.org/pragma.html#pragma_integrity_check)
