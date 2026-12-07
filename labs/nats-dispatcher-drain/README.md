# Core NATS：Java 消费者下线时怎样处理已进客户端的消息？

**解决什么问题？** 面单生成订阅者下线时，第一条发货消息正在执行，另外两条已经到了客户端队列。马上关闭 Dispatcher 会放弃排队的回调。改用排空可以处理这两条，但排空不会自动等待应用另外提交的线程池任务。

**怎么使用？** 下线先做 `dispatcher.drain(Duration)`，用期限等待返回结果；回调若把工作交给自己的线程池，则还要追踪并等待这批任务完成，再关线程池与连接。不要把停止订阅、消息已交给回调、业务已落库当成同一个成功信号。

## 接入点与场景

Core NATS 把订单更新发到面单主题，Java JNATS Dispatcher 执行回调。实例收到下线通知后，让客户端停止收新消息并消耗已收到的队列；已有回调继续运行。示例用锁存器卡住第一条、检查 pending 确好有两条等待，再比较两种下线方式。

```java
var drained = dispatcher.drain(Duration.ofSeconds(4));
boolean dispatcherOk = drained.get(5, TimeUnit.SECONDS);
if (!dispatcherOk) {
    // 按业务规则登记未完成，不能标为已处理。
}
// 回调如使用应用自己的执行器：在剩余下线预算内等待已登记业务任务。
// 确认回调与业务工作后再关闭客户端、执行器和数据库等依赖。
```

实际服务应从一个总截止时间扣除各阶段耗时。回调若提交后台任务，任务必须在回调返回前登记，否则停止时会漏等；不应给每个任务重复分配完整的停机预算。要求订阅者重启后仍可重投时，使用持久化 JetStream 与业务幂等，不把 Core NATS drain 当成持久化或重试承诺。

## 运行示例

准备 NATS Server 2.11.8、JDK 21、Python 3 和 `io.nats:jnats:2.27.0`。使用 [服务端发布页](https://github.com/nats-io/nats-server/releases/tag/v2.11.8) 与 [Java 客户端发布页](https://github.com/nats-io/nats.java/releases/tag/2.27.0)。脚本启动自己的回环 broker，用临时目录存放日志和实际端口；不使用外部 NATS。

```sh
NATS_SERVER=/path/to/nats-server JNATS_JAR=/path/to/jnats-2.27.0.jar \
  sh labs/nats-dispatcher-drain/verify.sh
```

| 对照 | 实际完成情况 |
| --- | --- |
| 直接 `closeDispatcher` | `000031` 已开始，等在队列的 `000032/000033` 未进入回调 |
| `drain`，逻辑在回调里完成 | 三条运单的回调全部运行完，排空返回成功 |
| `drain`，回调只提交应用线程池 | 排空已成功时，应用处理 `000034` 尚未完成；应用自己等待才能拿到结果 |

只覆盖单节点 Core NATS、未丢弃的客户端缓冲、单 Dispatcher 和应用侧一个模拟业务任务。不验证宕机恢复、JetStream、生产事件或外部数据库。参考 [JNATS 2.27.0 Consumer.drain 的源码与注释](https://github.com/nats-io/nats.java/blob/2.27.0/src/main/java/io/nats/client/Consumer.java)。
