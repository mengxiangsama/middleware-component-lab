# MySQL InnoDB：即时加列也会等表元数据锁

**解决什么问题？** 新版订单服务要读发货状态。旧事务读过订单但未结束；即使指定 `ALGORITHM=INSTANT`，迁移仍可能等待表元数据锁，后到的普通查询也跟着排队。

**怎么使用？** 用专用迁移连接给元数据锁等待设上限，超时就暂停发版、查实际列状态；旧事务正常结束后重试，再开放新版。过渡期间旧应用的 INSERT 和 SELECT 写明列名。

1. 在与目标版本和表形态一致的预发验证是否支持即时加列。显式指定算法，不让服务器自动回退为更重的方案。若不支持，另评估发布窗口或迁移工具。
2. 专用连接执行下方 SQL。`lock_wait_timeout` 是**每次**元数据锁获取的等待预算，不是整次作业的截止时间；`innodb_lock_wait_timeout` 管行锁，不能代替前者。5 秒是实验值。若应用通过 Flyway 管理表结构，确认设置作用于实际的迁移连接，并在失败后核查数据库结构及迁移历史；本例没有执行 Flyway。
3. 用等锁会话状态和 `performance_schema.metadata_locks` 排查持锁事务，不自动强杀业务会话。超时或连接中断不能当作列肯定不存在；先核查再重试。执行完成后核对旧行和旧路径新写行的默认值。省略列名的 INSERT、按列位置映射或其他 DDL 不在本例的兼容保证内。

```sql
SET SESSION lock_wait_timeout = 5;
ALTER TABLE orders
    ADD COLUMN shipping_state VARCHAR(16) NOT NULL DEFAULT 'PENDING',
    ALGORITHM=INSTANT;
```

[MySQL 元数据锁](https://dev.mysql.com/doc/refman/8.0/en/metadata-locking.html) · [InnoDB 在线 DDL](https://dev.mysql.com/doc/refman/8.0/en/innodb-online-ddl-operations.html) · [等待参数](https://dev.mysql.com/doc/refman/8.0/en/server-system-variables.html#sysvar_lock_wait_timeout) · [8.0.46 源码](https://github.com/mysql/mysql-server/blob/mysql-8.0.46/sql/mdl.cc)

## 运行与核对

从仓库根目录用非 root Linux x86_64、Python 3（含 pip）、curl、dpkg-deb 运行：

```sh
sh labs/mysql-instant-ddl-metadata-lock/verify.sh
```

2026-12-22，云端 Linux x86_64、MySQL 8.0.46/InnoDB、PyMySQL 1.1.2，真实回环实例。

| 操作 | 实测结果 |
| --- | --- |
| 旧事务读订单后不结束，启动即时加列，再发普通查询 | 先观察迁移等待元数据锁，再观察后到查询也等 |
| 迁移等待超时 | 1205，列未创建；旧事务还开着，后到查询已恢复，读到订单 101 / 1,990 分 |
| 释放旧事务后重试 | 加列成功。旧式显式列 INSERT 写入订单 102 / 590 分；旧、新订单的状态均为 PENDING |

未验证复制、Flyway/Spring 启动、其他 DDL、目标生产锁预算或整个发布流程。
