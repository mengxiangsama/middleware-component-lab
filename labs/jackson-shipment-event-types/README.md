# Jackson 3 用类型字段区分同一 Topic 的发货事件

仓库服务和承运交接服务可以用同一个发货事件 Topic。打包完成事件要提供箱数，交接完成事件要提供承运商。先在 JSON 中约定稳定的 `eventType`，再由 Jackson 按已登记的类型名把消息读成对应的 Java record。

| 组件 | 在项目中的用法 |
| --- | --- |
| 发货事件生产者 | 在公共字段 `shipmentId` 之外保留事件名和对应的业务字段。 |
| 消息总线和 Java 消费者 | 将收到的 JSON 交给约定的 `ShipmentEvent` 类型，后续根据业务事件调用对应处理器。 |
| Jackson 3 | 用 `@JsonTypeInfo` 读取事件类型名，用 `@JsonSubTypes` 绑定明确登记的 record。 |

## 接入步骤

1. 声明 [Maven 依赖](pom.xml) `tools.jackson.core:jackson-databind:3.3.0`。Jackson 映射器来自 `tools.jackson.databind`，示例里的注解来自 `com.fasterxml.jackson.annotation`。
2. 在 [`ShipmentEvent` 接口](src/test/java/io/github/middlewarelab/jacksonevents/ShipmentEventTest.java) 配置 `@JsonTypeInfo(use = Id.NAME, property = "eventType")`，为打包和交接两个实现登记事件名。
3. 消费者通过 `readValue(payload, ShipmentEvent.class)` 读单条，批量接口可传 `TypeReference<List<ShipmentEvent>>`。遇到缺失或未登记的类型会收到 `InvalidTypeIdException`，应用可以按消息兼容策略记录或隔离。
4. 生产者向该合约写消息时，可以用 `writerFor(ShipmentEvent.class)` 序列化，事件名会随具体 record 写入。

## 运行与验证

在仓库根目录用 JDK 17 运行。本实验直接传入消息 JSON，验证序列化与反序列化。

```sh
./mvnw -B -ntp -f labs/jackson-shipment-event-types/pom.xml clean test
```

| 输入 | 实测结果 |
| --- | --- |
| 打包及交接事件组成的一批消息 | 依次得到 `ShipmentPacked("S-42", 3)` 和 `ShipmentHandedOver("S-42", "east-courier")`。 |
| 将打包事件重新写为 JSON | 输出带 `"eventType":"shipment.packed"`，能再读回同一个值。 |
| 未登记的 `shipment.rerouted` 或缺少 `eventType` | 两者均在反序列化时得到 `InvalidTypeIdException`。 |

## 官方资料

- [Jackson 3.3 发布说明](https://github.com/FasterXML/jackson/wiki/Jackson-Release-3.3)
- [Jackson 注解类型处理](https://github.com/FasterXML/jackson-annotations/wiki/Jackson-Annotations#type-handling)
