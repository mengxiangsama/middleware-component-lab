# JSONata + Node.js 统一承运商状态回调

## 在项目中解决什么问题

不同承运商回调中的运单号、状态和时间长得不一样。如果下游库存或订单服务分别处理这些字段，接一家承运商就需要改多处。接收层可以执行一份 JSONata 映射，把外部回调转为内部统一事件，再交给发货订单处理。

## 怎么一起用

1. 在 Node.js 服务安装 JSONata。将已知承运商的映射放在服务代码里。[Alpha](alpha.jsonata) 读取平铺字段、带偏移的 ISO 时间和内部定义的状态码对应关系。[Beta](beta.jsonata) 读取嵌套字段，再转换以秒计的时间戳。
2. 回调入口根据来源选择映射，调用 [normalizeCarrierEvent](normalize.mjs)。应用启动时编译表达式，处理回调时对解析出来的 JSON 调用 `evaluate()`。本例输出 `shipmentId`、`status` 和统一到 UTC 的 `occurredAt`，用于发货流程。
3. 映射如果没有匹配状态，或缺少运单号、时间格式不合法，转换失败。接入系统时可以识别这样的输入，避免写入正常的状态流。本实验直接调用转换函数，用合成回调验证，回调验签和持久化由实际应用处理。

## 运行与验证

使用 Node.js 22，从仓库根目录执行。

```bash
npm --prefix labs/jsonata-carrier-webhook ci
npm --prefix labs/jsonata-carrier-webhook test
```

Node.js 22.16.0、JSONata 2.3.0 实测，[四组测试](normalize.test.mjs)通过。

| 输入 | 实测结果 |
| --- | --- |
| Alpha 的 `PU` 与 Beta 的 `collected` | 两份 JSON 都生成运单 `CN-701`、状态 `PICKED_UP`、时间 `2026-12-03T01:40:00.000Z` |
| Alpha 的 `DL` 与 Beta 的 `signed` | 原始字段不同，内部状态都为 `DELIVERED` |
| 未登记的承运商或尚未映射的状态 | 转换报错 |
| 运单号为空、ISO 时间解析失败或秒时间戳传成字符串 | 转换报错 |

[JSONata Node.js 集成](https://docs.jsonata.org/using-nodejs) · [嵌入和 evaluate](https://docs.jsonata.org/embedding-extending) · [日期时间函数](https://docs.jsonata.org/date-time-functions) · [JSONata v2.3.0](https://github.com/jsonata-js/jsonata/releases/tag/v2.3.0)
