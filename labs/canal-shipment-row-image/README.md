# MySQL → Canal TCP：保留「没带运单」和「明确清空」的区别

**解决什么问题？** 发货状态变成已交运时，消费者要使用当时的运单号。只改状态的行事件可能省略运单，后续真正撤销运单却会传 SQL NULL；两者不能按同一种更新处理。最新表也不能补历史。

**怎么接入？** 能修改发货服务，优先把历史事件快照与状态写入同一事务的 [Outbox](../../docs/scenarios/shipment-outbox-event.md)。只能接 CDC 且业务需要前后值时，让实际写入会话生成 FULL，用 Canal 客户端收 Protobuf，在反序列化后用 `RowData.getBeforeColumnsList()` 和 `getAfterColumnsList()` 检查必需列。找不到 `Column` 是缺字段；找到且 `getIsNull()` 为真才是清空。不要用 `getValue().isEmpty()` 推断。仅维护当前投影时才可结合可信基线顺序合并补丁。

MySQL 写入 InnoDB 并产生 ROW binlog，Canal 读取并传输 `RowChange`，Java 客户端按前后镜像提取业务事件。消费者要先按发货单＋修订＋事件类型保存业务效果或持久化隔离记录，再确认消息；缺必要字段标记待核对，不能当正常发货。这里的 Java 是只读取证程序，它确认的是测试批次，未验业务入库与重投。

## 复现

Linux x86_64 非 root；脚本要求只有本地回环网卡的隔离环境，禁止用于现有实例。依赖 Bash、Python 3、JDK 21、包含运行库的 MySQL 8.0.46、Canal 1.1.8 官方 deployer，以及 Maven 坐标 `com.alibaba.otter:canal.client:1.1.8` 对应的 JAR。复制配置到专用目录，不改发行包。用非 root 用户：

```bash
export MYSQL_HOME_DIR=/absolute/path/to/mysql-8.0.46
export CANAL_DIST=/absolute/path/to/canal-deployer-1.1.8
export CANAL_CLIENT_JAR=/absolute/path/to/canal.client-1.1.8.jar
export LAB_DIR="$(mktemp -d)"
bash labs/canal-shipment-row-image/run.sh
# 先核对输出，结束后删除这个专用目录。
```

修订 2 只改状态，修订 3 显式清空运单，修订 4 改最终状态，修订 5 回滚。客户端对比两份真实 TCP 数据，另外从 MySQL 核对最终两个运单均为 NULL。详见[验证记录](verification.md)和[实际客户端](InspectShipment.java)。TCP Protobuf 与 RocketMQ 的 Flat JSON/二进制传输并非同一段链路，不应将这份结果外推到用户的 ONS、RocketMQ 或 Flat JSON。

- [Canal 1.1.8 发行版](https://github.com/alibaba/canal/releases/tag/canal-1.1.8)
- [Canal 客户端示例](https://github.com/alibaba/canal/wiki/ClientExample)
- [Canal 行事件转换源码](https://github.com/alibaba/canal/blob/canal-1.1.8/parse/src/main/java/com/alibaba/otter/canal/parse/inbound/mysql/dbsync/LogEventConvert.java)
- [MySQL 行镜像配置](https://dev.mysql.com/doc/refman/8.0/en/replication-options-binary-log.html#sysvar_binlog_row_image)

后续验证：[RocketMQ Flat JSON／二进制的实际消息对照](../canal-rocketmq-shipment-replay/README.md#shipment-mq-row-images)。不改变本页 TCP 实验的验证范围。
