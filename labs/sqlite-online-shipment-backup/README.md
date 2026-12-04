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
