# MySQL：积分兑换撤销按原扣账全额返还一次

**解决什么业务问题？** 原来实扣 8000 积分，取消时商品标价已变成 12000。如果两个请求各返一次，或按当前标价退，都会把余额记错。已返成功但客户端没看到响应时也不能再返一次。

**建议怎么使用？** 已审批的取消单携带可信的钱包和原扣账 ID。用同一 MySQL/InnoDB 事务锁住原扣账，按它的不可变实扣金额记一条返还流水、增加余额，再一起提交。流水主键是「钱包＋原扣账」，请求 ID 仅作为首次入账的审计字段。

1. 入口先根据登录身份校验钱包归属，从已授权的取消单拿原扣账 ID。客户端不能自行决定金额、批准状态或钱包归属。本例 `redeem_debit` 只放已入账的扣减，原金额不改；示例把审批标记放在原扣账行，生产可通过同库权威取消记录实现。若审批可撤回，撤回与返还必须遵循同一锁顺序、明确已返后的状态政策。
2. 在 JDBC 或驱动上使用一条连接和显式事务。[代码](reverse.py) 先按主键 `SELECT … FOR UPDATE`，再读已登记返还。若已有一致流水，返回原金额和首次请求，不再次改余额；发现历史错额就待人工，不自动修改。首次执行必须有审批，按原扣账金额插入返还、累加余额。统一先锁扣账、再更新钱包；不要在事务里调用外部服务。
3. 只有提交后才确认成功。提交结果未知时，仍按原业务键查或有限重试，不换原扣账 ID，不拿调用者的新请求号再建一条流水。连接状态不明时用新连接；可重试数据库错误须回滚整笔事务后再试，不能从中间一步续。实际断线和锁超时恢复不在本试验范围。
4. 用独立连接检查同一原扣账只出现一条正向返还，且钱包余额增加同样数额。历史只有零散线索、已有错额或无可信原流水，先用[只读对账](../mysql-wallet-reversal-audit/README.md)；不要用新写入流程覆盖旧流水。

只适用于单钱包单资产、同库且只允许一次完整撤销。允许部分撤销时要另建每次授权与额度门禁；跨库余额不能直接承诺这个原子性。所有写路径须遵守相同协议，唯一约束本身不能替代余额事务。

## 运行

非 root 的 x86_64 Linux，Python 3、curl、dpkg-deb；脚本下载固定版本，用合成钱包启动隔离 MySQL，不需要 Docker。

```sh
sh labs/mysql-wallet-reversal-write/verify.sh
```

[表定义](schema.sql) · [验证代码](verify_write.py) · [MySQL 锁定读](https://dev.mysql.com/doc/refman/8.0/en/innodb-locking-reads.html) · [事务语句](https://dev.mysql.com/doc/refman/8.0/en/commit.html) · [锁等待观察表](https://dev.mysql.com/doc/refman/8.0/en/performance-schema-data-lock-waits-table.html)。

2026-12-11 北京时间，托管 Debian Linux x86_64 / CPython 3.12.16 / PyMySQL 1.1.2 / MySQL 8.0.46 InnoDB 回环 TLS。两个独立连接使用不同请求 ID，第二个先读到旧的 REPEATABLE READ 快照，再从 MySQL 锁等待表观察到它在等原扣账行。首请求提交前其他连接仍见余额 1000、零返还；提交后余额 9000、只有一条原实扣 8000 的返还；后来请求复用首个凭据，不按 12000 标价。另验插入流水后故障、余额越界 MySQL 1690，两者均不留下新流水或错误余额；同钱包合法重试可正常完成。错误钱包及未审批取消无新余额变更。未测真实 API、授权来源、实际网络断线、部分撤销、跨库同步、迁移或负载。

<a id="shared-balance"></a>

## 两笔不同的兑换同时取消：两条返还流水都有，余额却少了

**解决什么问题？** 同一钱包原余额 1000，订单 A 和 B 分别退回 8000、6000。按原扣账唯一键能防止同一笔重复返还，但两个不同扣账可以分别通过检查。如果 B 先读到旧余额 1000，再等待 A 提交，写入预先算好的 7000，仍会覆盖 A 的 8000。

**怎么用？** 在售后服务的同一 InnoDB 事务里，沿用原扣账锁和返还唯一键。首次成功插入流水后执行 `UPDATE wallet SET balance_units=balance_units+? WHERE wallet_id=?`，让数据库在取得钱包行锁后按当前值累加；幂等回放不再执行加法。不要把查询余额当作随后无条件 SET 的基数。如果规则依赖更新前余额，用钱包行的锁读或条件更新，所有相关写路径采用一致的加锁顺序。单有唯一键、行锁等待或把隔离级别换成 READ COMMITTED，都不能修复应用预先计算的旧值覆盖。

```sh
sh labs/mysql-wallet-reversal-write/verify.sh --shared-balance
```

依赖沿用本实验的 Linux x86_64、非 root、Python/PyMySQL、curl 与 dpkg-deb；脚本启动独立 MySQL，不用 Docker。回看 [入账实现](reverse.py) 和 [对照代码](verify_shared_balance.py)。对照使用 READ COMMITTED，避免把缺失返还记录的间隙锁混入钱包行竞争。两个事务分别锁不同原扣账，测试从 `performance_schema.data_lock_waits` 观察到后来者等待的是同一个钱包行。提交前独立连接见余额 1000、无流水。两个事务均提交后查询 `wallet.balance_units` 及同钱包的 `reversal_credit`：

| 余额更新办法 | 两条流水 | 最终余额 |
| --- | --- | ---: |
| 先读 1000，等锁后绝对赋值 | 8000、6000 | 7000，丢失 8000 |
| 原流水幂等 + 行内累加 | 8000、6000 | 15000，重试两笔仍为 15000 |

2026-12-14，托管 Debian 13 x86_64、CPython 3.12.16、PyMySQL 1.1.2、真实 MySQL 8.0.46/InnoDB 回环 TLS。未测实际钱包 API、返还与另一类扣减并发、授权链路或跨库。[MySQL UPDATE 表达式使用当前值](https://dev.mysql.com/doc/refman/8.0/en/ansi-diff-update.html)。
