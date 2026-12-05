# Apache Avro：新发货状态由旧消费者转人工，不误发通知

## 解决什么问题，怎么使用

承运商更新了事件契约，新增「海关暂扣」状态。旧对账消费者不认识它：没有回退值会读失败，错误设成「已发货」又会触发客服通知。用 Avro 的 **reader 枚举默认值**把陌生状态读成 `UNKNOWN`，由业务逻辑将其转人工，不触发发货通知。

准备 JDK 21、curl 和 Maven Central 网络。在仓库根目录执行：

```sh
sh labs/avro-shipment-status-enum/verify.sh
```

脚本在临时目录下载 Apache Avro 1.12.2 及样例依赖；用真实 Avro 二进制编码和解码，不需要 Broker、注册中心或 Docker。

## 在哪里接入

1. 生产者用新 writer schema 序列化，保留全限定记录和枚举名称，新增 `CUSTOMS_HOLD`。需让消费端拿到这条消息对应的 writer schema；真实线路可用登记的 schema ID。若手上只有一段原始 Avro 二进制，不能假装 reader schema 就是 writer schema。
2. 先部署支持 `UNKNOWN` 的读者；在 reader schema 的**枚举**上声明它，不是给记录字段填默认值。下面是老读者的一部分：

   ```json
   {"type":"enum","name":"ShipmentStatus","symbols":["UNKNOWN","READY","SHIPPED"],"default":"UNKNOWN"}
   ```

3. Java 用 `new GenericDatumReader<GenericRecord>(writerSchema, readerSchema)` 解析。已知状态正常路由；`UNKNOWN` 只能等待核对，不得当发货完成。若需要判断真正收到的未知符号，保留原始消息和 writer schema 标识：转成 `UNKNOWN` 后读者记录里没有原符号。
4. 在明确业务规则及部署顺序后才扩展生产者。Registry 的兼容性检查与业务路由是两层，测试要断言是否发送通知，不只看反序列化没抛异常。

## 如何核对业务结果

| writer 发出的值 | reader 枚举设置 | 本机结果 |
| --- | --- | --- |
| `CUSTOMS_HOLD` | 无默认值 | 抛出 AvroTypeException |
| `CUSTOMS_HOLD` | 默认 `UNKNOWN` | 转人工，保留运单 `000123-1` |
| `CUSTOMS_HOLD` | 默认 `SHIPPED`（反例） | 解码成功，却误入已发货通知分支 |
| `SHIPPED` | 默认 `UNKNOWN` | 正常进入已发货通知分支 |

另用新 schema 对同一段二进制恢复 `CUSTOMS_HOLD`。本机只验证字符串路由结果，不发通知，不连接消息队列、注册中心或物流系统。

[Avro Schema Resolution 官方规范](https://avro.apache.org/docs/1.12.0/specification/#schema-resolution) · [Avro 1.12.2 Java Resolver 源码](https://github.com/apache/avro/blob/release-1.12.2/lang/java/avro/src/main/java/org/apache/avro/Resolver.java)
