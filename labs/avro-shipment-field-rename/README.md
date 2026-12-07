# Apache Avro：滚动发布时重命名运单字段

**解决什么问题**：运单事件字段从 `shipment_no` 改成 `shipment_id` 时还有旧生产者和旧消费者在运行。新消费者能读旧消息，不代表旧消费者能读新消息。给新字段默认空串也可能让解析通过却丢掉真实运单号。

**怎么使用**：先让所有消费者具备读取两种 writer schema 的能力，再切换生产者字段。新 reader 字段可写 `{"name":"shipment_id","type":"string","aliases":["shipment_no"]}`；如果消费者暂不改应用字段名，可为保留旧名的 reader 加反向别名。需要 JDK 21、curl 和 sh，不需要 Broker：

```bash
sh labs/avro-shipment-field-rename/verify.sh
```

## 接入发布过程

1. 保留历史 writer schema 的 ID，以便用历史 schema 解析旧消息。示例让 writer 按旧、新 schema 真正编码两条二进制记录，reader 用传入的 writer schema 和自己的 reader schema 解析。
2. 先升级所有消费组。升级中的应用可以保留旧字段名，在 reader schema 加 `aliases: ["shipment_id"]`，也可以迁移到新字段名并加旧名别名。别名配置在 reader 是本例的兼容关键，不是给 writer 加一个别名就能救仍未升级的消费者。
3. 用线上的序列化路径和兼容策略分别验证旧读新、新读旧和回滚，再切生产者。生产者已经写过新格式后，不要回滚到只认旧字段名的 reader。解析通过也要核对运单 ID 非空，不能拿默认值继续生成运单业务副作用。

| writer → reader | 实测 |
| --- | --- |
| 旧 → 新 reader（带旧名别名） | 读到 `shipment_id="000021"`。 |
| 新 → 完全未升级的旧 reader | 缺少必填 `shipment_no`，解码失败。 |
| 旧或新 → 临时桥接 reader（仍用旧名，带新名别名） | 都能读出 `shipment_no="000021"`。 |
| 旧 → 只给新字段空默认值、不设别名 | 解析成功但运单号为空；仓库另一个字段仍正常。 |

示例测试 Apache Avro Java 1.12.2 的实际二进制编码和解析，不运行 Schema Registry、不验证其他语言和 RPC，也不测试滚动部署编排。 [Avro 别名](https://avro.apache.org/docs/1.12.0/specification/#aliases) · [Schema resolution](https://avro.apache.org/docs/1.12.0/specification/#schema-resolution)
