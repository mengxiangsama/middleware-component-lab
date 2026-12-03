# LiteFlow + Java：按履约方式给订单分流

订单服务收到待履约请求后，仓库自提和快递共用一套发货校验，但要转交不同的后续步骤。这个实验用 LiteFlow 的 XML 规则组合 Java 组件。校验失败时写入拒绝结果，校验通过后只执行快递或自提中的一个动作。

## 怎样接入

1. 引入 `com.yomahub:liteflow-core:2.16.3`。应用启动时用 `LiteflowConfig#setRuleSource` 指向 [规则文件](src/main/resources/rules/shipment-routing.el.xml)，然后用 `FlowExecutorHolder.loadInstance` 初始化一次执行器。本实验直接使用 Java，不依赖 Spring。
2. 在规则文件里给 [Java 组件](src/main/java/io/github/middlewarelab/liteflow/ShipmentNodes.java) 注册 ID。`validate` 是布尔组件，检查箱数大于零。通过后，`chooseMethod` 根据履约方式返回 `shipOrder` 或 `authorizePickup` 的 ID。普通组件把处理结果写进本次执行的 `ShipmentContext`。
3. 订单服务调用 `execute2Resp("shipmentRouting", request, ShipmentContext.class)`，先检查响应是否成功执行，再根据上下文里的业务状态推进订单。校验拒绝也是按规则完成的一种结果，响应的 `isSuccess()` 仍为 `true`。

```text
IF(validate, SWITCH(chooseMethod).TO(shipOrder, authorizePickup), rejectOrder);
```

在业务项目里，快递分支可以调用 TMS 创建运单，自提分支可以调用 WMS 登记可领取任务。示例动作生成交接结果，LiteFlow 记录执行轨迹。接入外部写操作时，以订单号做幂等，避免同一请求重试时重复建单。

## 运行验证

在仓库根目录使用 JDK 17 执行，首次运行需要下载 Maven 依赖，无需启动服务。

```bash
./mvnw -B -ntp -f labs/liteflow-shipment-routing/pom.xml clean test
```

测试实际加载并运行 XML 规则。测试从 LiteFlow 响应的 `getExecuteStepQueue()` 读取轨迹，按顺序断言每个节点，并检查未选动作的执行次数为零。

| 输入 | 实测执行顺序 | 实测结果 |
| --- | --- | --- |
| `SHIP-101`，东仓，快递，2 箱 | `validate → chooseMethod → shipOrder` | `READY_TO_SHIP`，`dispatch-east` |
| `SHIP-102`，西仓，自提，1 箱 | `validate → chooseMethod → authorizePickup` | `READY_FOR_PICKUP`，`pickup-west-SHIP-102` |
| `SHIP-103`，东仓，快递，0 箱 | `validate → rejectOrder` | `REJECTED`，`cartons must be positive` |

## 官方资料

- [LiteFlow 官方仓库](https://github.com/dromara/liteflow) · [版本更新记录](https://liteflow.cc/pages/88c2d1/)
- [纯 Java 安装运行](https://liteflow.cc/pages/59e827/) · [JDK 支持范围](https://liteflow.cc/pages/7cf080/)
- [条件编排 IF](https://liteflow.cc/pages/e76999/) · [选择编排 SWITCH](https://liteflow.cc/pages/d90483/) · [数据上下文](https://liteflow.cc/pages/501abf/) · [步骤信息](https://liteflow.cc/pages/e5ed0d/)
