# SQLite Online Backup API 复制正在写入的发货库

## 这个组件在项目中解决什么问题

本地发货工具用 WAL 保持读写并行。交接报表或恢复演练需要一份可独立打开的快照。只复制主数据库文件可能漏掉已经提交、但仍在 WAL 里的运单，而且副本的 `quick_check` 仍可能通过。

SQLite Online Backup API 通过数据库连接复制逻辑快照。预期是备份包含已提交的运单，但不包含另一连接尚未提交的写入；验收同时看库结构和具体运单。

## 怎么使用

1. 准备带 `sqlite3` 的 Python 3.9+，无额外包。保留应用写连接，备份任务另开只读源连接。通过 `Connection.backup(target, pages=16, sleep=0.05)` 复制到新的目标连接。[可复制入口](backup_shipments.py) 不覆盖已有文件，源不存在也不创建空源库。
2. 备份结束，关闭目标，用独立连接重开，查 `PRAGMA quick_check`，再对照该备份预计包含的业务 ID、金额或导出水位。不要仅凭文件存在或库能打开就交付。先写到私有临时位置，验收后再向下游暴露备份；本示例函数不是共享目录的发布协议。
3. 给外层备份任务配置时间预算；API 的 `sleep` 是重试间隔，不是总超时。生产还要决定备份频率、保留、加密及恢复演练，不从此演示推断长事务下的性能。

```sh
python3 -B -m unittest discover -s labs/sqlite-online-shipment-backup -v
```

## 怎么核对结果

Debian 13 x86_64 云电脑，Python 3.12.16、SQLite 3.53.1。 [测试](test_backup_shipments.py) 先做检查点，再写入 S-102 并提交，随后插入未提交的 S-103。

| 恢复用的文件 | 重新打开后 | 金额 |
| --- | --- | ---: |
| 只复制主库文件（反例） | S-101，检查虽然通过但漏了一笔 | 120 分 |
| S-103 尚未提交时在线备份 | S-101、S-102 | 200 分 |
| S-103 提交后再次备份 | S-101、S-102、S-103；旧快照仍是两笔 | 360 分 |

另外验证拒绝覆盖已有目标、源不存在时清理失败目标。本例为本机隔离数据库，不模拟整机崩溃或远端备份。

- [SQLite Online Backup 官方文档与 C 示例](https://www.sqlite.org/backup.html) · [SQLite 官方镜像源码](https://github.com/sqlite/sqlite/blob/master/src/backup.c) · [Python sqlite3 备份示例](https://docs.python.org/3.12/library/sqlite3.html#sqlite3.Connection.backup)

<a id="pinned-handoff"></a>

## 逐页备份时换了一张运单，怎样确保文件与交接清单一致？

**解决什么问题？** 第 7 版是运单 `000021`、`000042`，交接期间有人用同运费的 `000088` 替换了第二张单。两版都为 2 张、200 分，文件也都能打开，但交接对象不同。增量备份在另一连接写入后可能从更晚的源状态重做，先读清单、再单独备份不能保证是同一批数据。

**怎么使用？** 单机 SQLite WAL 库可以用独立只读连接执行 `BEGIN`，在该连接上**实际读一遍**清单，再在同一连接的同一读事务内执行 Online Backup。用状态表 `handoff_state(id, revision)` 保存当前版；所有影响交接的修改必须在同一写事务内递增版本。示例运单表为 `shipment(id TEXT PRIMARY KEY, freight_cents INTEGER NOT NULL)`，版本行固定 `id=1`。两个表的最小写入和并发变更见[测试夹具](test_handoff_backup.py)。

1. 调用 [backup_handoff](handoff_backup.py) 给出源路径、私有目录下未使用的候选路径、预期版本号。建立读快照后发现版本不符就拒绝，不拿最新版本冒充旧请求。清单记录版本、张数、金额和按运单号固定顺序计算的逐行摘要。
2. 复制完成后及时释放源读事务。目标库关连接再重开，对比 `quick_check` 和独立重算的清单，验收成功才交付文件与清单。摘要仅覆盖示例的运单号和运费；真实交接要包含全部需要复核的业务字段。不要把候选文件目录直接暴露给下载方，文件与清单的正式发布需单独设计。
3. WAL 允许另一个连接仍提交，但长读可能延后 WAL 回收。限定备份大小和运行时长；`sleep` 不是总时限。若是延后重试并且源已换版，应取已发布的第 7 版文件或报告版本不可用，不会自动重建旧版。

运行：

```sh
python3 -B -m unittest discover -s labs/sqlite-online-shipment-backup -v
```

Linux x86_64、CPython 3.12.16、SQLite 3.55.0 实测：真实独立写连接在第一批页复制完成后提交第 8 版。未固定的副本为 `000021/000088`；固定第 7 版为 `000021/000042`，金额都是 200 分。重试已不存在的第 7 版拒绝，选第 8 版可备份。中断回调后不留候选文件，已有目标不覆盖。仅单机隔离，不验掉电、对象存储、加密、正式发布或长读压力。

参考 [Online Backup API 与 C 例子](https://www.sqlite.org/backup.html) · [备份步进与重启](https://www.sqlite.org/c3ref/backup_finish.html) · [WAL 快照隔离](https://www.sqlite.org/isolation.html) · [官方测试](https://github.com/sqlite/sqlite/blob/master/test/backup.test)。
