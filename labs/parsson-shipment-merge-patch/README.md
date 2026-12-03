# Eclipse Parsson + Java 运单 JSON Merge Patch

## 项目中解决什么问题

客服需要把运单上的「放前台」备注清掉，而只修改通知渠道的请求应保留备注。普通可空字符串容易把两种请求都绑定成 Java 的 `null`。保留 JSON 请求的原始字段，再用 JSON Merge Patch 合并，接口就能区分省略字段和主动删除字段。适合修改对象型资源的部分字段，渠道列表这类数组按整组提交。

## 怎么一起用

1. 加入 Jakarta JSON Processing API `jakarta.json:jakarta.json-api:2.1.3` 和运行时实现 `org.eclipse.parsson:parsson:1.1.9`。Java 服务调用 JSON-P 的 `JsonReader` 和 `JsonMergePatch`，Parsson 负责解析与执行合并。
2. HTTP 层接收 `PATCH /shipments/{id}` 和 `Content-Type: application/merge-patch+json`，按路径与调用者权限加载现有运单。用 `JsonReader.readValue()` 读取请求体，保留显式 JSON `null`。
3. 调用 [ShipmentMergePatch.apply](src/main/java/io/github/middlewarelab/shipmentpatch/ShipmentMergePatch.java)。运单规则只允许对象补丁、可清空的字符串备注，以及由 `SMS`、`EMAIL`、`PUSH` 组成的通知渠道数组。校验全部字段后，用 `Json.createMergePatch(patch).apply(current)` 得到新的 JSON 对象。应用可以在合并后校验业务状态，再以原运单版本为条件保存，避免覆盖并发更新。

在 RFC 7396 中，省略的成员保持原值，显式 `null` 删除成员，数组整体替换。例如 `{"notificationChannels":[]}` 会保留渠道字段，同时将它变成空数组。示例直接验证 Java 服务层，HTTP 路由、权限和持久化由接入项目负责。

## 运行与验证

在仓库根目录使用 JDK 17 执行。

```bash
./mvnw -B -ntp -f labs/parsson-shipment-merge-patch/pom.xml clean test
```

在 macOS ARM64、JDK 17.0.16、Parsson 1.1.9 实测 12 项全部通过。测试读取真实 JSON 字符串、确认加载 Parsson 提供者，并将合并后的完整运单与预期比较。

| 请求变化 | 核对结果 |
| --- | --- |
| 只提交 `"notificationChannels":["PUSH"]` | 保留 `Leave at reception`，原渠道 `["SMS","EMAIL"]` 整组替换为 `["PUSH"]` |
| 提交 `"deliveryInstructions":null` 和 `"notificationChannels":[]` | 删除备注成员，保留空的渠道数组，原运单对象仍保留原值 |
| 只提交新备注 `Use east entrance` | 备注更新，渠道、编号、仓库和状态保留 |
| 提交受保护字段、未知字段、非法值或顶层数组 | 在应用补丁前抛出对应校验错误 |

查阅 [Parsson 1.1.9 发布说明](https://github.com/eclipse-ee4j/parsson/releases/tag/1.1.9)、[Jakarta JsonMergePatch API](https://jakarta.ee/specifications/webprofile/10/apidocs/jakarta/json/JsonMergePatch.html) 和 [RFC 7396](https://www.rfc-editor.org/rfc/rfc7396.html)。
