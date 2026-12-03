# Java 用 JSON Schema 在发布前校验订单履约事件

自提和配送订单共用一类履约事件。配送需要地址，自提可以省略地址。事件中的字段拼错或混入未约定的字段时，可以在生产方发布前返回明确错误，避免下游收到无法处理的订单。

| 组件 | 在项目中的分工 |
| --- | --- |
| JSON Schema Draft 2020-12 | 约定履约方式、地址结构，以及何时必填和允许哪些字段。 |
| NetworkNT JSON Schema Validator | 在 Java 中读取契约并验证最终 JSON，返回失败关键字、位置和字段。 |
| 事件生产方 | 校验通过后才把同一份 JSON 交给发布接口。 |

## 接入步骤

1. 写好订单事件的 [Schema 文件](src/test/resources/order-fulfillment.schema.json)。顶层要求 `orderId` 和 `fulfillmentMethod`。当 `fulfillmentMethod` 为 `SHIP` 时，`if` 与 `then` 要求存在 `shippingAddress`。自提 `PICKUP` 可以省略地址。[JSON Schema 条件校验](https://json-schema.org/understanding-json-schema/reference/conditionals#if-then-else)
2. 在顶层事件和内层地址对象分别设置 `additionalProperties: false`，让两层的字段拼写错误都能定位。新增事件字段时，一起更新契约和生产方。[JSON Schema 对象字段](https://json-schema.org/understanding-json-schema/reference/object#additionalproperties)
3. 引入 `com.networknt:json-schema-validator:3.0.9`。应用初始化时以 Draft 2020-12 加载本地 Schema，在发布前验证最终序列化的 JSON。错误列表为空时调用发布接口，否则将错误转成业务反馈。[实验 POM](pom.xml) · [测试代码](src/test/java/io/github/middlewarelab/ordereventschema/OrderEventSchemaTest.java)

```java
var errors = schema.validate(json, InputFormat.JSON);
if (errors.isEmpty()) {
    publisher.accept(json);
}
```

## 运行与验证

准备 JDK 17+ 和可下载 Maven 依赖的网络。实验使用 NetworkNT 3.0.9 的 Jackson 3 版本。从仓库根目录执行。

```sh
./mvnw -B -ntp -f labs/json-schema-order-validation/pom.xml clean test
```

2026-12-03 在 macOS ARM64、JDK 17.0.16 和 NetworkNT 3.0.9 上实测，1 项测试通过。测试以本地回调记录发布调用，只收到两条对应合法自提和配送订单的 JSON。

| 提交的事件 | 实测校验或发布结果 |
| --- | --- |
| `PICKUP`，省略地址 | 通过并进入发布回调。 |
| `SHIP`，地址包含 `city` 和 `line1` | 通过并进入发布回调。 |
| `SHIP`，缺少 `shippingAddress` | 根对象报 `required`，字段为 `shippingAddress`。 |
| `PICKUP`，额外携带 `shipmentNote` | 根对象报 `additionalProperties`，字段为 `shipmentNote`。 |
| `SHIP`，地址额外携带 `cityCode` | `/shippingAddress` 报 `additionalProperties`，字段为 `cityCode`。 |

## 官方资料

- [NetworkNT JSON Schema Validator 3.0.9](https://github.com/networknt/json-schema-validator/releases/tag/3.0.9) · [Java 接入示例](https://github.com/networknt/json-schema-validator/tree/3.0.9#usage)
- [JSON Schema Draft 2020-12](https://json-schema.org/draft/2020-12)
