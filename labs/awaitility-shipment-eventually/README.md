# Awaitility + JUnit 验证异步面单状态

发货请求返回成功时，订单可能仍在等承运商创建面单。集成测试可以用 Awaitility 有限轮询查询结果。面单就绪时通过测试，承运商明确拒绝时立即报告业务原因。即使消息处理速度变化，测试也可以直接检查业务状态和最终结果。

## 怎样接入集成测试

1. 以测试依赖引入 `org.awaitility:awaitility:4.4.0`，让 JUnit 用例发起一次请求。将 `until` 的条件接到查询接口或读模型，例如查询发货单并检查面单是否已生成。等待期间重复执行的查询应当只读。
2. 用 `await("label for SHIP-101")` 给等待目标命名，用 `atMost` 设等待上限，用 `pollInterval` 设查询间隔。
3. 用 `failFast("carrier rejected label request for SHIP-101", ...)` 识别承运商已拒绝的终态。命中后抛出 `TerminalFailureException`，诊断信息包含拒绝原因。

## 运行验证

在仓库根目录使用 JDK 17 运行。示例用独立消费线程更新内存中的发货状态；第一次读取待处理状态后，线程才写入承运商结果。首次运行需要下载 Maven 依赖。

```bash
./mvnw -B -ntp -f labs/awaitility-shipment-eventually/pom.xml clean test
```

| 承运商结果 | 实测结果 |
| --- | --- |
| 创建面单 | 至少两次状态查询，先观察到 `PENDING`，再观察到 `LABEL_READY`，最终面单号为 `LBL-101` |
| 拒绝创建 | 先查询到 `PENDING`，检测到 `CARRIER_REJECTED` 时抛出带拒绝原因的 `TerminalFailureException`，此后额外检查就绪条件 0 次 |

同一段等待配置用于两个分支。测试断言观察到的状态、异常类型和检测拒绝后的轮询次数，允许拒绝前的轮询次数随线程调度变化。

## 官方资料

- [Awaitility 4.4.0 源码](https://github.com/awaitility/awaitility/tree/awaitility-4.4.0)
- [Awaitility 使用文档](https://github.com/awaitility/awaitility/wiki/Usage) · [Fail-Fast Conditions](https://github.com/awaitility/awaitility/wiki/Usage#fail-fast-conditions)
