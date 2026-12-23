# 发货 CDC：状态更新只带部分列，不能当历史快照

**解决什么问题？** 订单首次交运时，需要向看板或下游通知发送当时的运单号。MySQL 只更新状态与业务修订号时，`MINIMAL` 行镜像可能没带运单号，甚至没带旧状态；稍后运单作废，回表只能读到新状态，不能补出原事件。

**怎么用？** 如果发货服务可改，优先用[同库 Outbox](../../docs/scenarios/shipment-outbox-event.md)：在状态成交的同一事务落完整业务事件。如果只能接 CDC 且必须识别状态变化并保存当时的运单号，在评估日志成本后让写入会话使用 `FULL`，并验收连接器消息的实际字段。仅维护当前状态的下游可采用补丁合并，但必须先有可信基线，按源顺序应用且区分缺列和显式 NULL，不适用于补造已丢失的历史通知。

## 接入状态变更处

1. 在**实际写入连接**核对 `SELECT @@session.binlog_format, @@session.binlog_row_image;`，在隔离环境分别切换两种镜像做同样的更新。持久设置要考虑 RDS 控制台参数、连接池旧会话和日志量；改设置不会补齐已经写入的旧日志。
2. CDC 连接器负责取事务及行前后镜像；业务消费者接在反序列化后、构造发货事件前。需要旧状态和新运单号时，按字段存在性与值分别校验。不要把缺列当清空，也不要把实时回查结果当事发现场。
3. 使用稳定业务键（例如发货单 ID＋发货修订号＋事件种类）落收件或业务结果，再确认消费。遇到缺必需字段，记录源事务、位点和业务号，暂挂受影响事务或按既有隔离流程持久留证，不能标记为正常已发布。历史恢复根据可信业务审计或原 Outbox；没有证据时保持待核对。消费者确认、异常隔离及补投应独立验收。

## 最小复现

需要 Linux x86_64 上的 MySQL 8.0.46 发行包（`mysqld`、`mysql`、`mysqlbinlog`）、Bash、Python 3.8+ 及发行包所需运行库。用非 root 用户运行，只绑定回环地址，不使用现有数据库。脚本仅初始化新的数据目录，退出时停止自己的实例。

```bash
export MYSQL_HOME_DIR=/absolute/path/to/mysql-8.0.46
export LAB_DIR="$(mktemp -d)"
bash labs/mysql-shipment-row-image/run.sh
# 核对后删除这个专用目录（含 binlog 和数据库），不要指向已有实例。
```

同样的两份发货单分别走 `MINIMAL` 与 `FULL`。修订 2 从待交运变为已交运，运单仍是 `881234`；修订 3 显式清空运单，修订 4 更新为最终状态。另在一个事务里写修订 5 后回滚。SQL 查询最终行；`mysqlbinlog --base64-output=DECODE-ROWS -vv` 读取两份真实日志，Python 按本实验固定列序核对。

预期：MINIMAL 修订 2 缺旧状态及运单号，不能生成历史事件；修订 3 的运单号明确是 NULL。FULL 可用修订 2 还原 `(发货单=2, 修订=2, 运单=881234)`，而此时实时查询已是修订 4 且运单为 NULL。两份日志均无滚回的修订 5。

不要在生产解析 `mysqlbinlog -vv` 的诊断文本；列序解释依赖事件对应的表结构。本实验不覆盖 Canal 或 RocketMQ 的字段编码、交付或 ACK，也不覆盖 RDS、历史模式变更、线上连接池和补偿吞吐。

- [MySQL 行镜像配置](https://dev.mysql.com/doc/refman/8.0/en/replication-options-binary-log.html#sysvar_binlog_row_image)
- [mysqlbinlog 行事件诊断输出](https://dev.mysql.com/doc/refman/8.0/en/mysqlbinlog-row-events.html)
- [对应版本工具源码](https://github.com/mysql/mysql-server/blob/mysql-8.0.46/client/mysqlbinlog.cc)
- [实测记录](verification.md)

后续验证：[Canal TCP 实际字段与 Java 消费检查](../canal-shipment-row-image/README.md)，覆盖 TCP Protobuf，不改变本页 MySQL 独立实验的验证范围。
