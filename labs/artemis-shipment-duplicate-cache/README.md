# Apache Artemis：用发布去重缓存挡住短期重发

## 解决什么问题，怎么使用

发货事件已发给 Broker，但发布端没收到发送结果，不知道该不该重试。用同一个业务事件 ID 重发时，Artemis 可以在发送地址的去重缓存仍有记录时丢弃重复消息。这个缓存有容量，不能等同于消费者或业务库永久只处理一次。

需要 JDK 21、Python 3.11+，以及校验过 SHA-512 的 [Apache Artemis 2.57.0 二进制发布包](https://artemis.apache.org/components/artemis/download/)。运行隔离的 JVM 内 Broker，无开放端口，不用 Docker：

```sh
python3 -B labs/artemis-shipment-duplicate-cache/verify.py /path/to/apache-artemis-2.57.0
```

## 接入步骤

1. 生产者给同一逻辑事件分配稳定 ID，所有重试复用它。Java Core API 通过 `Message.HDR_DUPLICATE_DETECTION_ID` 设置（协议属性 `_AMQ_DUPL_ID`）。不要给两个不同业务动作误用同一个 ID。
2. Broker 按地址维护固定容量的环形 ID 缓存。调 `id-cache-size` 前结合重试跨度和每地址流量。设 `persist-id-cache=true` 并使用持久存储，可以保留已持久化的缓存供正常重启后读取。
3. 收到时的去重是 Broker 对发送的判定。业务消费者仍需按事件 ID 做幂等，例如在同一事务写处理记录和业务状态。旧 ID 被逐出后可以再次进入队列，不应因此重复发货。
4. 示例将容量设为 2 方便看到逐出，不是生产推荐值。真实发布结果丢失、宕机和复制切换需要按实际拓扑另行联调。

## 如何核对

同地址重发 `shipment-101` 时只有首发入队；同一 ID 发到另一地址可入队。正常关闭后，用同一临时持久目录重新启动 Broker，原地址重发仍抑制；写入两个新 ID 后，最早 ID 被逐出，再重发则到达接收者。真实 Broker 使用 JVM 内连接，未模拟网络丢包、非正常停机或业务库。

[Artemis 发布去重](https://artemis.apache.org/components/artemis/documentation/latest/duplicate-detection.html) · [Artemis 2.57.0 官方源码](https://github.com/apache/artemis/tree/2.57.0)
