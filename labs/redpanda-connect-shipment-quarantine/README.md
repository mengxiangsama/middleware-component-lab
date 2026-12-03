# Redpanda Connect：发货事件校验和隔离

## 在项目中解决什么问题

发货数据流里可能混进不完整的 JSON、未知状态或格式错误的运单号。只因一条坏数据就停下整个数据流，会耽误后面的有效发货事件。Redpanda Connect 可以用 Bloblang 把有效数据转换成下游格式，同时保留坏数据原文和原因，交到单独的输出。

## 怎么一起用

1. 在 [pipeline.yaml](pipeline.yaml) 里先把原始行保存在消息元数据，再解析 JSON，要求运单号是非空字符串，将 `READY` 与 `SHIPPED` 转为下游状态。
2. 映射抛出错误时，`catch` 生成带 `original` 和 `error` 的记录，并标记为 `quarantine`。`switch` 按标记将消息送入有效或隔离输出。
3. 本例用 stdin 输入，用两个 JSON Lines 文件观察输出。接入 Kafka 或 Redpanda 时，可根据项目配置接入输入主题和两个输出主题。下面的实验直接验证数据校验、状态转换和隔离逻辑。 [Kafka 输出连接器](https://docs.redpanda.com/connect/components/outputs/kafka_franz/)

## 运行与验证

准备 Python 3 和 Redpanda Connect。使用 macOS ARM64、Python 3.13.7、Redpanda Connect 4.120.0 实测，官方发行包核对了 SHA-256。

```bash
python3 -B labs/redpanda-connect-shipment-quarantine/verify.py --redpanda-connect /absolute/path/to/redpanda-connect
```

[验证脚本](verify.py)向实际运行的 CLI 送入六条合成记录，从两个临时文件逐条核对结果。

| 输入 | 实测结果 |
| --- | --- |
| S101 的 `READY` 与 S102 的 `SHIPPED` | 有效文件中得到 `ready` 和 `shipped` 两条事件。S102 在坏数据之后仍可处理 |
| S103 的未知状态及损坏的 JSON | 隔离文件分别记录原文及状态未知、JSON 解析失败 |
| 缺少运单号或把运单号传成数组 | 隔离文件记录原文及运单号类型错误 |

脚本完成后清理输出文件，实验关闭了 HTTP 监听。

[Redpanda Connect 4.120.0](https://github.com/redpanda-data/connect/releases/tag/v4.120.0) · [catch](https://docs.redpanda.com/connect/components/processors/catch/) · [switch 输出](https://docs.redpanda.com/connect/components/outputs/switch/)
