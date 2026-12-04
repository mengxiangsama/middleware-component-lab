# Jackson 3：运单 ID 双写迁移时拒绝冲突

## 解决什么问题，怎么使用

发货消费者从 `shipment_id` 迁移到 `shipmentId`。只有一个字段或两个都写且完全相同时应继续处理，以字符串保留 `000123-1`。两个字段不一致时，不应因为消息中的字段先后顺序改变要更新的运单。这里只把同一语义的旧名和新名视作别名，不把订单号当作运单号。

准备 JDK 21、curl 和 Maven Central 网络。示例使用 Jackson Databind 与 Core 3.3.0、Jackson Annotations 2.23；脚本下载到独立目录，退出即清理，不改 Maven 缓存。

```sh
sh labs/jackson-shipment-alias-conflict/verify.sh
```

## 接入步骤

1. 用 `STRICT_DUPLICATE_DETECTION` 拒绝同名 JSON 键重复。它不会认为 `shipment_id` 和 `shipmentId` 是重复键。
2. 在绑定业务对象前先读 JSON 对象，分别读取这两个键。出现的值必须是非空字符串；不要把数字转换成字符串，也不要合并不同业务字段。
3. 两值不相同则返回输入错误；相同或只存在一个则构造仅包含 canonical `shipmentId` 的对象。这里只展示最小 ID 对象；接完整事件时列出允许的字段或按事件类型校验。
4. 通过后才交给发货处理器。无论兼容迁移持续多久，同一消息重投仍需单独处理幂等。

## 验证范围

用同一个真实 Jackson mapper 对照：只用 `@JsonAlias` 时，两个冲突顺序分别得到 `000124-1`、`000123-1`；加上校验，两种顺序都拒绝。正常 3 个，拒绝 8 个（包括数字、字段重复与尾随文档）。只在 JVM 内解析合成消息，不包含队列、业务数据库或承运商。

[Jackson 别名契约](https://github.com/FasterXML/jackson-annotations/blob/2.x/src/main/java/com/fasterxml/jackson/annotation/JsonAlias.java) · [Jackson Core 重复键检测](https://github.com/FasterXML/jackson-core/blob/3.x/src/main/java/tools/jackson/core/json/DupDetector.java)
