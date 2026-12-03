# Temporal + Java 用 Signal 等待发货审批

高价值订单进入待发货后，仓库可能要等主管确认再放行。审批来自另一个服务，时间取决于人工处理。订单 Workflow 用 `Workflow.await` 等待审批条件，后台用 Query 查看进度，审批服务用 Signal 通知对应发货单。

## 怎样接入订单服务

1. 订单服务引入 `io.temporal:temporal-sdk:1.41.1`，为每张发货单启动一个 Workflow。实验直接把发货单号（`SHIP-101`）用作 Workflow ID。Worker 从 `shipment-approval` 任务队列取任务并执行已注册的 [Workflow](src/main/java/io/github/middlewarelab/temporal/ShipmentApprovalWorkflowImpl.java)。
2. 后台通过 `@QueryMethod status()` 读取 `WAITING` 等状态，Query 不推进流程。审批服务完成权限校验后，用同一个 Workflow ID 获取客户端代理并调用 `@SignalMethod approve(...)`，传入发货单号和审批人。Signal 返回表示 Temporal 已接收消息，业务状态以 Query 或 Workflow 结果为准。
3. Worker 收到与当前 Workflow ID 一致的发货单号后记录审批人，`Workflow.await` 条件满足，流程返回 `APPROVED` 对应的审批结果。消息里的发货单号不一致时，Signal 处理器累计忽略次数，流程继续等待。如果下一步要写仓库系统，可通过 Activity 发起外部调用，并按发货单号识别重试。需要处理审批逾期时，可以给等待阶段增加超时分支。

## 运行验证

在仓库根目录使用 JDK 17 运行。测试自动启动 Java SDK 自带的内存测试服务和一个 Worker，首次需要下载 Maven 依赖。

```bash
./mvnw -B -ntp -f labs/temporal-shipment-approval-signal/pom.xml clean test
```

| 操作 | 实测结果 |
| --- | --- |
| 启动 `SHIP-101` 并查询 | `WAITING`，忽略信号数 0 |
| 向该 Workflow 发送发货单号为 `SHIP-404` 的审批消息 | Worker 处理后仍为 `WAITING`，忽略信号数 1 |
| 发送发货单号为 `SHIP-101` 的审批消息 | 流程完成，返回 `SHIP-101` 和审批人 `warehouse-supervisor`，随后查询为 `APPROVED` |

测试轮询 Query，确认第一条 Signal 已被处理，再发送正确的 Signal。测试服务内存状态随进程结束释放，实测范围是客户端、测试服务与 Worker 之间的消息传递及流程状态。

## 官方资料

- [Temporal Java SDK 1.41.1](https://github.com/temporalio/sdk-java/releases/tag/v1.41.1) · [Java SDK 支持范围](https://github.com/temporalio/sdk-java/tree/v1.41.1#requirements)
- [Java Workflow 消息传递](https://docs.temporal.io/develop/java/workflows/message-passing) · [Java SDK 测试套件](https://docs.temporal.io/develop/java/testing-suite)
