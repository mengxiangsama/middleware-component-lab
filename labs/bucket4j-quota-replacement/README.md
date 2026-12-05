# Bucket4j：热更新限流配置，不意外发满新额度

## 解决什么问题，怎么使用

门店报价桶原先每分钟补 100 个令牌，已经消耗 95 个。运营把新额度收紧到 20。如果直接删桶重建，门店会立刻得到 20 个令牌，比修改前剩的 5 个还多。用 Bucket4j 的 `replaceConfiguration` 指定如何继承余额，再核对修改后的第一笔是否应该被放行。

准备 JDK 21、curl 和 Maven Central 网络。在仓库根目录运行：

```sh
sh labs/bucket4j-quota-replacement/verify.sh
```

脚本临时下载 Bucket4j 8.23.0，验证后清理 JAR。

## 在哪里接入

1. 已有桶放在稳定的门店键下。每条限额配置使用稳定的 bandwidth ID；多个时间窗口在配置调换顺序时也要保持 ID。此例只有 `quotes-minute`。
2. 组装新的 `BucketConfiguration`，调用 `bucket.replaceConfiguration(newConfig, strategy)`。不要无意以 `RESET` 擦掉旧桶状态。选择策略取决于要保留绝对余额，还是只保留新旧容量的同一比例。先做实测，不能仅看新容量。
3. 修改后继续通过同一桶调用 `tryConsume`。当全部额度用完时，根据新补发速度返回等待时间。分布式后端的写一致性、不同版本节点错误及跨存储迁移需要额外测试。

## 如何核对

| 从 100 收紧到 20，旧桶余额 5 | 放行数量 |
| --- | ---: |
| RESET：忘记旧状态 | 20 |
| AS_IS：保留余额但不超过新容量 | 5 |
| PROPORTIONALLY：按容量比例继承 | 1 |

旧余额 50 时，AS_IS 得到 20，按比例得到 10。新桶耗尽后，时钟推进到 2.999 秒仍拒绝，3 秒时正好再放行 1 次。真实 Bucket4j、单 JVM、自定义测试时钟；不运行 HTTP、Redis 或生产流量。

[Bucket4j 8.23.0 令牌桶 API](https://github.com/bucket4j/bucket4j/blob/8.23.0/bucket4j-core/src/main/java/io/github/bucket4j/Bucket.java) · [令牌继承策略源码](https://github.com/bucket4j/bucket4j/blob/8.23.0/bucket4j-core/src/main/java/io/github/bucket4j/TokensInheritanceStrategy.java)
