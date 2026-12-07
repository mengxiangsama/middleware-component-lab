# SQLite WAL：报表读事务退出后才能收回日志空间

**解决什么问题？** 门店发货报表打开长读事务。扫码端还可以继续写，WAL 文件却没缩小，即使后台发出的普通检查点没有报错。归档任务不应该把“命令成功”当作“空间已回收”，更不能直接删 WAL 文件。

**怎么使用？** 把业务报表的读事务限定在取数阶段；输出文件或慢网络传输放到事务结束后。检查点读取三列 `busy、log、checkpointed`，不能只看第一列；有滞后时找长期读者，释放报表读事务后再核对文件大小。需要回收文件时，在维护窗口执行 `TRUNCATE`，避免依赖长等待。

## 最小运行

Python 3.12+ 标准库 SQLite，不安装依赖。从仓库根执行：

```sh
python3 labs/sqlite-wal-checkpoint-report/verify.py
```

三条连接只访问本轮临时文件：报表保持 `BEGIN` 后的旧快照，扫码独立提交第二行，维护连接执行下列命令并读取结果。关闭自动检查点、等待设为 0 仅用于复现，不是上线建议。

```sql
PRAGMA wal_checkpoint(PASSIVE);
-- 记录三列；0 不代表所有帧已写回。
PRAGMA wal_checkpoint(TRUNCATE);
-- 仅在连接可接受等待的维护路径调用，核对是否 busy。
```

## 核对业务与空间

1. 旧报表读到 1 行 2 件，扫码提交后新连接读到 2 行 7 件。
2. 旧读事务在场时，PASSIVE 的第一列为 0 但写回帧少于日志帧；TRUNCATE 标记忙，字节数不降。
3. 报表提交后重做 TRUNCATE，WAL 变成 0 字节；报表重读和写端仍是 2 行 7 件。不同数据库分页大小、并行读者或事务顺序可能改变具体字节数与帧数，断言只依赖行为。

只测试本机文件上的 SQLite 和三条连接，不测生产吞吐、长读者治理、备份或损坏恢复。若要核对快照可见性和冲突错误码，另见 [WAL + JDBC 快照示例](../sqlite-wal-snapshot/README.md)。[官方 WAL](https://www.sqlite.org/wal.html) · [wal_checkpoint](https://www.sqlite.org/pragma.html#pragma_wal_checkpoint) · [上游测试](https://github.com/sqlite/sqlite/blob/master/test/wal.test)
