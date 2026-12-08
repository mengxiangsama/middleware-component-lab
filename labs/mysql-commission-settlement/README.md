# MySQL 8.0 / InnoDB：佣金结算重放只记一次，但保留两条流水

## 这个组件在项目中解决什么问题？

佣金结算要同时扣待结算、增加可提现。一个业务操作只有一个结算号，却有两条不同方向的流水。只以事件 ID 唯一会挡住其中一条，两次通知都执行又会多转余额。

## 怎么使用？

1. 账户表、操作表及流水表都用 InnoDB。按账户、操作类型和**稳定业务引用**唯一约束操作；流水主键另加方向。一个实际支付即使收到不同投递 ID，仍使用同一业务付款引用。金额使用整数分，样例业务币种固定；生产按租户、渠道和币种定义引用作用域。
2. 所有修改同一账户的入口按相同顺序取锁：`SELECT ... FOR UPDATE` 锁账户主键行 → 尝试插入操作 → 写明细、更新余额 → 一次提交。异号的结算也要排队重新核对待结算余额。不要在两条流水之间提交。
3. 只把操作表的重复键（1062）作为重放入口，再用锁定读比较原始金额、费率及日期；变更了就报冲突，不覆盖原记录。其他数据库错误必须冒泡并回滚。生产应对 1213/1205 按事务范围和业务幂等键有界重试，不把它们当重复通知，本例未注入超时或死锁。
4. 月报只汇总已计提增量，余额之间转移不重复计入收益。佣金算法和付款、提现、退款是不同边界。

Linux x86_64，非 root，Python 3.12、pip、curl、dpkg-deb、sha256sum；请在隔离测试机从仓库根目录运行。脚本下载并校验固定的 MySQL Community 8.0.46、Debian libaio 包；解包但不安装系统服务。只启本次随机回环端口，无需 Docker 或生产账号。该版本用 `--socket=` 关闭本机 Unix 监听、`--mysqlx=OFF` 关闭 X Protocol；保持 `127.0.0.1` 且使用本轮证书和随机口令，不能用它替换生产配置。

```sh
sh labs/mysql-commission-settlement/verify.sh
```

| 独立连接核对什么 | 合成数据实测 |
| --- | --- |
| 两笔 1.99 元，每笔按示例 1% 向下截分；付款重投 | 待结算 2 分，可提现 0，重投没有再加 |
| 第一条流水后人为抛错 | 回滚后仍 2/0，结算操作与结算流水均为零 |
| 同键结算并发重放 | 第三连接看到 InnoDB 行锁等待；最终 0/2、一条结算操作、扣待结算和加可提现各一条 |
| 不同结算号同时争同一账户余额 | 后来的事务等锁，重新读到余额不足并回滚，未留额外结算操作 |
| 同键改金额及月汇总 | 改金额拒绝；已计提共 2 分，不按月原付款合计重算成 3 分 |

2026-12-08，Debian 13 x86_64、CPython 3.12.16 / PyMySQL 1.1.2 / MySQL Community Server 8.0.46；真实 InnoDB、默认 REPEATABLE READ。仅测试合成单库事务；没有跑真实支付、提现、退款、复制或现行费率。启动进程与临时数据由测试关闭和清理。

[业务场景](../../docs/scenarios/commission-settlement-replay.md) · [锁定读](https://dev.mysql.com/doc/refman/8.0/en/innodb-locking-reads.html) · [InnoDB 错误处理](https://dev.mysql.com/doc/refman/8.0/en/innodb-error-handling.html) · [MySQL 8.0.46 监听实现](https://github.com/mysql/mysql-server/blob/mysql-8.0.46/sql/conn_handler/socket_connection.cc#L1290)

<a id="jdbc-replay"></a>

## Java / Connector/J：不能把 executeUpdate()==1 当成首次入账

连接参数会改变「受影响行数」的语义。这个实测里，空更新的 `INSERT ... ON DUPLICATE KEY UPDATE` 在 `useAffectedRows=false` 时首次与重放都返回 1；设为 true 后首次为 1，重放为 0。客户端与服务端预处理都复测，显式设置 `compensateOnDuplicateKeyUpdateCounts=false`。**不要靠更改线上连接池参数来兜幂等**。用账户行锁、操作表普通 INSERT 和已存业务数据的锁定读：只识别已知唯一键的 1062，内容相同才是重放、不同则冲突，两种连接设置下都只转一次。

**锁超时仍要显式回滚整笔事务。** 负例先写标记，再等被占用的余额行；1205 后，本连接仍能看到前一条未提交标记，其他连接看不到。执行 `rollback()` 后，新连接仍看不到标记或明细，按原业务键重试才写两条流水。安全实现先锁余额再写操作，异常仍整笔回滚。没有把 1213 模拟为已验证，也不把断线后的提交结果直接当作失败。

在上面的 Linux 依赖之外，装 Java 21（含单文件编译模块和 keytool）。默认入口下载并校验 Connector/J 8.4.0 JAR，Java 只连本次回环实例并验证临时 CA。

```sh
sh labs/mysql-commission-settlement/verify.sh --jdbc
```

2026-12-08，OpenJDK 21.0.13.1 / Connector/J 8.4.0 / MySQL 8.0.46 / InnoDB。两种连接设置、有无服务端预处理的计数对比共四组；安全路径在两种计数设置下通过，1205 真超时、回滚后重试通过。不代表所有驱动版本、连接池设置、死锁重试、真实提现或退款。

[Connector/J 连接属性](https://dev.mysql.com/doc/connector-j/en/connector-j-connp-props-connection.html#cj-conn-prop_useAffectedRows) · [MySQL 重复键更新](https://dev.mysql.com/doc/refman/8.0/en/insert-on-duplicate.html) · [InnoDB 错误处理](https://dev.mysql.com/doc/refman/8.0/en/innodb-error-handling.html)
