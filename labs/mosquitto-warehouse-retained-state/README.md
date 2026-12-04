# Mosquitto + MQTT 5 给仓库新订阅者提供可过期的状态快照

## 这个组件在项目中解决什么问题

库位大屏刚上线，需要立即知道当前剩余箱位，而不是重放所有变更；但历史状态如果不再有效，也不能一直展示。MQTT 发布时使用 `retain`，broker 会为主题保留最新状态。MQTT 5 的 `MessageExpiryInterval` 或显式清空可以让过期状态不再提供给新订阅者。

预期是新大屏只收到最新值；仓区撤除后不再收到旧快照；短期值过期后也不再被重放。

## 怎么使用

1. 准备 Mosquitto 2.0.22、Python 3.9+，在虚拟环境运行 `python -m pip install -r labs/mosquitto-warehouse-retained-state/requirements.txt`。供一个仓区使用一个固定状态主题。只给预期要保留的状态消息设置 `retain=True`，普通事件不要混入同一主题。
2. 发布当前箱位作为 QoS 1 retained 消息。状态有时效时设置 MQTT 5 的 `MessageExpiryInterval`（秒）。撤销保存的状态用同主题、零字节负载、`retain=True`；现有订阅者可能也会收到这条清空消息，页面要能解释为清除而不是有效计数。
3. [验证脚本](verify.py) 独立启动 broker、创建新客户端并等待 SUBACK。它用同一主题的非保留探针区分「无旧快照」和「客户端其实没订阅成功」。在项目中，若需要离线历史或处理确认，另用持久会话、事件日志和幂等消费；不能把 retained 当历史队列。

```sh
python3 -B labs/mosquitto-warehouse-retained-state/verify.py /path/to/mosquitto
```

## 怎么核对结果

Debian 13 x86_64 云电脑、GCC 14.2.0、CPython 3.12.16、Mosquitto 2.0.22、Paho 2.1.0。实际回环 MQTT 5；使用官方 tag 构建 broker、以官方 Paho 源码运行 Python 客户端。临时 broker 无持久化，仅在回环地址为测试开放。

| 场景 | 实测 |
| --- | --- |
| 已发布剩余 3 和剩余 1 的保留消息 | 新订阅者仅收到剩余 1，消息带 retained 标记 |
| 同主题发布空 retained | 下一新订阅者仅收到实时探针 |
| 设 2 秒寿命的新状态 | 先收到最新剩余 2，寿命结束后，新订阅者仅收到实时探针 |

未验证跨 broker 复制、安全配置或生产部署。禁止将实验匿名监听暴露给生产。

- [MQTT 5 官方规范](https://docs.oasis-open.org/mqtt/mqtt/v5.0/os/mqtt-v5.0-os.html) · [Mosquitto v2.0.22 源码](https://github.com/eclipse-mosquitto/mosquitto/tree/v2.0.22) · [Paho v2.1.0](https://github.com/eclipse-paho/paho.mqtt.python/tree/v2.1.0)
