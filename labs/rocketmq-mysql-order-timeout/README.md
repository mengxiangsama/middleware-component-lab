# RocketMQ 延时检查 + MySQL 补扫：到期关单，但不重复归还

**解决什么问题？** 希望订单到期时就检查，但消息可能重复、消费端处理可能失败、下单方也可能完全没发出消息。付款、关单和库存状态仍以 MySQL 为准。

**怎么使用？** 在已有 RocketMQ 的项目中，由 Broker 负责到期唤醒，由 MySQL 的扫描补漏。消息消费者调用与补扫共用的[条件关单事务](../mysql-order-timeout/README.md)，只有收到已经提交的成功结果或确认无需关单才确认消息。短暂失败返回重试；不要以发送成功或消费线程运行当作订单已关闭。

| 接入点 | 最小实现 |
| --- | --- |
| 下单服务 | 订单及预留提交后，向 `message.type=DELAY` Topic 发订单 ID，RocketMQ 5.3.4 自带的 Java Remoting 客户端用 `Message#setDeliverTimeMs(到期Unix毫秒)`；样例没有实现 DB 和发消息的可靠双写。 |
| 到期消费者 | [CheckoutWake.java](CheckoutWake.java) 只发请求，不自行判断是否关闭。HTTP 为 200（已提交或幂等空操作）返回消费成功；遇到 503 或连接失败返回 `RECONSUME_LATER`。例子保留有限重试，真实系统还需 DLQ、查询与告警。 |
| 订单服务和补扫 | [本机 HTTP 端点](integration.py)调用真实 MySQL。事务重新核对到期及本地状态，成功关单才归还两个 SKU；[扫描 SQL](../mysql-order-timeout/scan.sql)走同一个函数，不依赖 Broker。 |

已有需求用 RocketMQ 时，这条路径可以比较**只有扫描**和**延时唤醒 + 扫描**。扫描路径部署少但触发有间隔；组合能提前叫醒并独立兜底，增加 Topic、消费重试和运维。两条路径都不能替代权威渠道对账，若实际已付款而本地还未认账，应进对账，不盲目关单。

## 运行与验收

非 root Linux x86_64、Java 21、Python 3（含 pip）、curl、unzip、dpkg-deb、sha256sum、sha512sum。RocketMQ 单节点仍会启动 HA 监听，因此脚本只在**网络命名空间仅有回环接口**时启动；普通工作机直接运行会安全退出。若隔离环境离线，可以先在外部下载并校验固定发行包，然后传入隔离环境已解包的 `LAB_ROCKETMQ_HOME`、`LAB_MYSQL_ROOT`、`LAB_LIBAIO_DIR`、`LAB_PYMYSQL_DIR`。不使用真实账号。

```sh
sh labs/rocketmq-mysql-order-timeout/verify.sh
```

| 操作 | 独立 MySQL 查询结果 |
| --- | --- |
| 到期 DELAY 消息两次送到同一单 | 实际到期后才触发；关一次，库存从 7/11 到 10/15，第二次不动。 |
| 另一单早已付款，或订单库中的到期时间比唤醒晚 | 分别保持 PAID 和 PENDING，两个 SKU 都仍为 7/11。 |
| 服务归还第一项之后失败，整个事务回滚并返回 503 | 旁观连接看到 PENDING／7/11；RocketMQ 真实重试（重投计数从 0 到 1），再提交到 CLOSED／10/15。 |
| 下单方完全没发消息 | 原单仍待付款；独立扫到并关闭，下一扫无遗漏，库存只归还一次。 |

2026-12-08 在 OpenAI 托管 Linux x86_64、OpenJDK 21.0.13.1、CPython 3.12.16、PyMySQL 1.1.2、官方 RocketMQ 5.3.4 单节点 NameServer/Broker 与真实 MySQL 8.0.46/InnoDB TCP/TLS 验证。范围为 Java Remoting 到隔离 HTTP 与 DB，不适用于直接推断阿里云 ONS/Proxy 客户端 API。未测试 Broker 重启/复制、DLQ 处理、真实支付、退款、跨库库存、生产定时集群以及自动创建订单后的可靠排程。这里的缺失消息由显式触发的一轮扫描补漏；持续调度另行验证。

参考：[RocketMQ 延时消息](https://rocketmq.apache.org/docs/featureBehavior/02delaymessage/) · [5.3.4 发行](https://rocketmq.apache.org/release-notes/2025/11/26/5.3.4/) · [源码 Message](https://github.com/apache/rocketmq/blob/rocketmq-all-5.3.4/common/src/main/java/org/apache/rocketmq/common/message/Message.java) · [未付款关单方案](../../docs/scenarios/order-unpaid-timeout.md)。
