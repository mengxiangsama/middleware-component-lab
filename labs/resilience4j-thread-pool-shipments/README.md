# Resilience4j 用有界线程池隔离承运商报价

报价服务调用承运商时，阻塞式请求可能长期占用应用的请求线程。将报价任务提交给 Resilience4j 的 `ThreadPoolBulkhead`，让专用工作线程执行，并限制等待队列。工作线程和队列同时占满时，调用方可立刻知道该承运商当前无法接收更多任务。

| 组件 | 在项目中的用法 |
| --- | --- |
| 发货报价服务 | 从 HTTP 请求收集承运商报价任务，提交给指定 bulkhead 后拿到 `CompletionStage`，按业务策略处理接受和拒绝。 |
| Resilience4j | 维护专用线程池、有上限的等待队列及拒绝事件。 |
| 报价客户端 | 在工作线程中调用承运商，按实际接口设置连接和读取超时。测试以锁存器控制首笔报价何时返回。 |

## 接入步骤

1. 声明 [`resilience4j-bulkhead:2.4.0`](pom.xml)。例子使用一个线程和一个等待槽，对这个承运商创建 `ThreadPoolBulkhead`。
2. 调用 `executeSupplier` 提交报价。调用方从返回的 `CompletionStage` 组合结果，也可以为该接口单独处理 `BulkheadFullException`。
3. 观察 `getMetrics().getQueueDepth()` 和拒绝事件。在正常关停时关闭线程池，项目中的池大小和队列容量应与承运商吞吐及可接受等待时间匹配。

## 运行与验证

在仓库根目录用 JDK 17 运行。JUnit 用固定锁存器让首笔报价等到测试释放，确保触发每个状态。

```sh
./mvnw -B -ntp -f labs/resilience4j-thread-pool-shipments/pom.xml clean test
```

| 提交动作 | 实测结果 |
| --- | --- |
| S101 第一个进入 | 由 `bulkhead-carrier-quotes-1` 线程执行，等待测试释放。 |
| 工作线程忙时提交 S102 | 进入队列，深度达到 1，提交方取得未完成的 future。 |
| 工作槽和队列都占用时提交 S103 | 抛出 `BulkheadFullException`，业务回调未执行，拒绝事件为 1。 |
| 放行 S101 | 依次完成 S101、S102，队列深度回到 0。 |

## 官方资料

- [Resilience4j Bulkhead 配置](https://resilience4j.readme.io/docs/bulkhead)
- [ThreadPoolBulkhead 2.4.0 API 源码](https://github.com/resilience4j/resilience4j/blob/v2.4.0/resilience4j-bulkhead/src/main/java/io/github/resilience4j/bulkhead/ThreadPoolBulkhead.java)
