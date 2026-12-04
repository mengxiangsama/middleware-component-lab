# Mosquitto MQTT 5：让多个发货索引 Worker 分工而不广播任务

## 这个组件在项目中解决什么问题

仓库每发出一条运单，两个搜索索引 Worker 都订阅同一个主题。如果它们是独立普通订阅，每个 Worker 都会收到同一条消息，各自更新一次索引。用 MQTT 5 共享订阅让同组 Worker 分工，同时让监控订阅仍看到完整的实时事件流。

## 怎么使用

1. 发件人仍向发货业务主题 `lab/warehouse/EAST/shipment/dispatched` 发布 QoS 1 消息，负载有稳定的业务 ID。发布主题**不加** `$share` 前缀。
2. 每个索引 Worker 使用各自的 MQTT Client ID，并订阅 `$share/indexers/lab/warehouse/EAST/shipment/dispatched`。Broker 为同一共享订阅分配消息。只做观察的监控独立订阅业务原主题，不加入索引组。
3. 索引以幂等键更新，并核对结果和重试。共享订阅是路由分工，不提供业务恰好一次、不承诺平均分工或全组顺序。离线会话持久化、全部 Worker 下线和处理失败需要单独验证。

需 Python 3、Mosquitto 2.0.22；从仓库根目录运行：

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r labs/mosquitto-shared-shipment-indexers/requirements.txt
.venv/bin/python -B labs/mosquitto-shared-shipment-indexers/verify.py /path/to/mosquitto
```

| 运行阶段 | 实测 |
| --- | --- |
| 两个索引 Worker 在同一共享订阅组 | 发出 8 个 ID，组内合计 8 个且当次无重复；实测各收 4，非协议保证 |
| 一个普通订阅者监控 | 收到上述全部 8 个 ID，未与 Worker 分抢 |
| A 收到 UNSUBACK 后下线，再发布 S-109 | B 和普通监控都收到 S-109 |

Debian 13 x86_64、GCC 14.2.0、CPython 3.12.16，使用 Mosquitto v2.0.22 和 Paho v2.1.0 官方源码实测 MQTT 5 回环。每阶段用独立普通探针主题标记该实验批次收齐，不用探针当业务消息。本例是隔离的匿名监听，不得直接用于生产；未实测跨节点、TLS、进程崩溃和 QoS 重投。

参考：[MQTT 5 共享订阅规范 §4.8.2](https://docs.oasis-open.org/mqtt/mqtt/v5.0/os/mqtt-v5.0-os.html) · [Mosquitto v2.0.22](https://github.com/eclipse-mosquitto/mosquitto/tree/v2.0.22) · [Paho 官方客户端 API](https://eclipse.dev/paho/files/paho.mqtt.python/html/client.html)
