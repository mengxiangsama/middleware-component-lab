# NATS JetStream：共享拉取消费者不要批量确认另一 Worker 的发货消息

## 这个组件在项目中解决什么问题

两个发货 Worker 共用同一个 durable pull consumer。Worker A 收到 2 件但还没完成，Worker B 先写完 5 件。若该 consumer 使用 `AckAll`，B 确认较后消息时会累计确认先前的消息，其中包括 A 的 2 件。表面没有待确认，实际只处理了 5 件。期望按条报告完成，让没完成的消息能够重投。

## 怎么使用

1. JetStream 保存发货事件，为可并行、乱序完成的处理端创建共享 durable pull consumer，设置 `AckPolicy=Explicit`（Python 是 `AckPolicy.EXPLICIT`）。复用现有 consumer 前核对服务端配置，不假定本地客户端传参会修改旧配置。
2. Worker 拉取后先写清业务结果，再发送这条消息的确认。可用 `ack_sync()` 等待服务端答复，但这只确认 Broker 接收，不能替代本地事务。重投要按稳定事件 ID 幂等，避免处理已提交但确认丢失的消息。
3. 用消费端实际应用的运单、件数以及 `num_ack_pending` 一起验收。仅看最终 pending=0 分辨不了漏单；本例两个独立连接绑定同一 consumer。

```python
cfg = ConsumerConfig(durable_name="workers", ack_policy=AckPolicy.EXPLICIT)
sub = await js.pull_subscribe(subject, durable="workers", stream=stream, config=cfg)
# 已写成业务结果后，才确认该消息
await msg.ack_sync()
```

需官方 [nats-server v2.12.6](https://github.com/nats-io/nats-server/releases/tag/v2.12.6)、Python 3 与 pip。从根目录运行，临时安装 `nats-py==2.13.0`，并启动独立的回环 Broker：

```sh
NATS_BIN=/path/to/nats-server sh labs/nats-jetstream-pull-ack-scope/verify.sh
```

| 策略 | B 确认 000042 / 5 件后 | 实际应用 |
| --- | --- | --- |
| AckAll | pending 从 2 到 0，等待超过 AckWait 没再拉到 000021 | 只完成 5 件 |
| AckExplicit | pending 到 1，重新拉到 000021 / 2 件，交付次数为 2 | 确认后 pending 为 0，共 7 件 |

实测 Debian 13 x86_64、nats-server 2.12.6、nats-py 2.13.0、CPython 3.12.16。用合成内存账本对照完成量，不涉及真实库、集群、网络故障、留存配置迁移或既有 durable 的修改。

参考：[NATS 消费确认文档](https://docs.nats.io/learn/jetstream/delivery-and-acknowledgment) · [NATS 2.12.6 consumer 实现](https://github.com/nats-io/nats-server/blob/v2.12.6/server/consumer.go) · [nats.py 官方仓库](https://github.com/nats-io/nats.py)
