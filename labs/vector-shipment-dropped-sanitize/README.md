# Vector Remap：失败事件走诊断分支，也要重新做字段白名单

**解决什么问题？** 发货日志在 Remap 中提取订单号和件数，正常日志已经删除原始备注。格式坏了或业务校验中止时，开了 `reroute_dropped` 的失败分支交给告警系统；这条分支得到的是原始事件，而不是正常分支的精简字段，可能带上本来不该外发的备注。

**怎么使用？** 在主 Remap 中开启错误/中止分流。不要将 `shape.dropped` 直接作为远程 sink 的输入；先增加独立的 Remap 重新构造允许的字段，再把精简事件发出去。如果值不适于输出，不要随意收集原文、原始异常文字或任意字段作为标签。

```toml
[transforms.shape]
type = "remap"
inputs = ["samples"]
drop_on_error = true
drop_on_abort = true
reroute_dropped = true
# source 写实际解析和字段白名单，见 vector.toml

[transforms.safe_reject]
type = "remap"
inputs = ["shape.dropped"]
source = '. = {"kind": "rejected", "reason": "shipment_record_rejected"}'
```

示例将两个输出写入本机控制台，用于检查真正交给下一环节的 JSON。生产若需保留分类/采集来源，明确限定来源和可用取值；不要直接复制事件的 message、metadata 或原始报错。

## 最小运行

Vector 0.62.0 官方二进制、Python 3.12，从仓库根运行：

```sh
python3 -B labs/vector-shipment-dropped-sanitize/verify.py "$(command -v vector)"
```

三行合成输入：一行有效 7 件、一行解析错误、一行件数为 0 导致 `abort`。负对照在本机捕获的输出含两份原文；实际配置保留 1 条合格发货事件及 2 条仅含固定原因的拒绝事件，无任何备注或原始 message。这里不访问网络 sink，不证明诊断保留策略、生产日志、运行错误日志或全链路脱敏已经完成。

[Vector Remap 和掉落分支](https://vector.dev/docs/reference/configuration/transforms/remap/) · [Vector 0.62.0 上游实现](https://github.com/vectordotdev/vector/blob/v0.62.0/src/transforms/remap.rs) · [官方发行](https://github.com/vectordotdev/vector/releases/tag/v0.62.0)
