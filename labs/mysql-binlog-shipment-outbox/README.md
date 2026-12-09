# MySQL binlog + SQLite：发货 Outbox 只在事务边界推进位点

**解决什么问题？** 一次发货把两条业务明细和相应 Outbox 一起提交。CDC 读完第一条时连接断开；如果把行事件的位置当恢复点，下一次连接可能跳过已读但尚未落地的明细。目标端写入中途失败时，位点也不能单独推进。

**怎么使用？** [源端表结构](schema.sql)的业务行与待发事件同一 InnoDB 事务提交。读取 MySQL `ROW` binlog，先缓存这笔交易的 Outbox 行；只有读到实际提交的 XID 事件，才在目标库同一事务写入这批行和提交后的位点。状态保存源 UUID、binlog 文件、偏移量。失败丢弃未完成批次，重新连接从目标库已提交的位点读。

## 接入分工

1. 写入端正常保存货件与 Outbox，事件 ID 按业务意图稳定生成。本例从已建立空白基线的完整 binlog 边界开始；保留历史时，应先决定初始全量、同步水位与保留期，不在消费开始时随便取最新位置。
2. 读取端核对源 UUID 和 binlog 配置，示例要求 MySQL 8.0.46、`ROW`、完整行镜像和元数据、未启用事务压缩。用不同的客户端 server ID 重连，只处理此表的 INSERT。库表过滤不限制复制账号能看到的整个源日志；生产应按数据权限审查，不照搬例程账号配置。
3. 目标 SQLite 同事务按事件 ID 验证和写入明细，再更新位点。汇总只看已提交行。同一 ID 的不同业务数据拒绝更新，不静默覆盖；来自落后位点的批次也不能回退进度。这里由单目标库保护同进同退；如果事件写入和位点在两个系统，需另做可重放的幂等写入与对账。
4. [代码](run_lab.py)只实现一台源的有限追读，包含正常轮转和旧文件已清理时拒绝的实验。上线还需处理源切换、文件重置、保留与拉取竞态、初始回填、大事务缓冲、网络退避、DDL 和权限。不要把本例的文件位点直接换到另一台源上；也不要把实验代码当高可用长驻消费者。

## 运行与核对

非 root Linux x86_64，Python 3（含 pip）、curl、sha256sum、dpkg-deb。验证脚本校验 MySQL 固定发行包，在回环上启动 TLS 实例，并在临时目录创建真实 SQLite 文件。无 Docker，无线上数据或账号。

```sh
sh labs/mysql-binlog-shipment-outbox/verify.sh
```

| 隔离故障或边界 | 实际结果 |
| --- | --- |
| 3 件和 9 件同一个源事务，另一笔 99 件在源端回滚 | 实际 binlog 在同一提交边界出现前两条，不出现 99。 |
| 第一条行事件已读，未读 XID 就关闭本地复制连接 | 目标仍 0 行且没移动位点；重连重新读完整的两条。 |
| 读到提交后写了目标第一条，再注入异常 | SQLite 回滚，独立连接看不到明细也看不到新位点。重试一次得到 2 行合计 12 件。 |
| 再从最新位点接收下一笔 5 件 | 目标 3 行合计 17 件；旧批次不能回退，最终断点重连没有新行。错源 UUID 被拒。 |

2026-12-09：OpenAI 云电脑 Linux x86_64、CPython 3.12.16、MySQL Community 8.0.46 / InnoDB、mysql-replication 1.0.17、PyMySQL 1.1.2、SQLite 3.53.1。真实复制连接、真实提交边界和目标数据库事务；故障是主动关闭复制连接及进程内注入回滚，不是停电或 MySQL 重启。该次没有验证 Canal、Debezium、Kafka、RocketMQ、RDS 主从切换、binlog 轮转或线上数据。轮转见后续单独证据。源端日志边界见 [MySQL 8.0 COMMIT/ROLLBACK](https://dev.mysql.com/doc/refman/8.0/en/commit.html) · [读取库与配置约束](https://pypi.org/project/mysql-replication/1.0.17/) · [返回发货场景](../../docs/scenarios/shipment-outbox-event.md)。

<a id="rotation"></a>

## 同一源发生 binlog 轮转，偏移变小还能接着读吗？

**可以，位点必须是源标识＋文件＋文件内偏移，不是单个数字。** 对照源端 `SHOW BINARY LOGS` 保留文件的顺序，再比较同一文件内的偏移。读取启动前核对源 UUID、文件是否存在及偏移范围。看到 Rotate 不等于货件已处理；下游仍在实际事务提交时，把新文件名、新偏移和业务明细一起写。上游持续轮转时应重新获取文件清单，不能持有陈旧清单替代实际读取结果。

- **重启从哪里读？** 从最后一次目标提交保存的旧文件位点追读。SDK 跟真实轮转事件切换新文件。新文件 offset 可能比旧文件小，但在源文件序列中靠后。
- **旧文件被清掉怎么办？** 拒绝跳到当前日志头，保留已提交的目标行和恢复点。从独立验证过的数据快照/其他可信来源重新对账并选择恢复位点。例程只验证缺文件的拒绝路径，不重建数据。
- **有哪些前提？** 同一源、同一日志历史、无改名或重置；源切换不能沿用文件号，UUID 一样也不代表日志从未被重置。本例不测试并发轮转与清理竞态、GTID、Canal、云 ONS、跨机故障或网络重试。

```sh
sh labs/mysql-binlog-shipment-outbox/verify.sh
```

2026-12-10 追加实测，托管 Debian 13 x86_64、CPython 3.12.16、MySQL 8.0.46 InnoDB、mysql-replication 1.0.17 / TLS、SQLite 3.53.1。原断点累计 17 件，轮转前再提交 4 件，`FLUSH BINARY LOGS` 后提交 6 件。真实旧日志恢复读到新文件，其提交偏移更小；写 6 件时注入目标异常，目标仍 4 行/21 件并停在旧文件；再次续读后 5 行/27 件，反向或过期写入不能回退。从旧文件已清理的位点启动，立即拒绝并保留目标提交状态。

[MySQL Binary Log](https://dev.mysql.com/doc/refman/8.0/en/binary-log.html) · [FLUSH](https://dev.mysql.com/doc/refman/8.0/en/flush.html) · [PURGE BINARY LOGS](https://dev.mysql.com/doc/refman/8.0/en/purge-binary-logs.html)。
