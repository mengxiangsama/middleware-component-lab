# Failsafe 区分承运商询价的总超时和单次超时

## 在项目中解决什么问题

结算服务查询承运商报价时，可能需要在一次缓慢的读取超时后重试。结算页面通常还要控制整次询价的等待上限。Failsafe 用 `RetryPolicy` 决定失败后是否再查，用 `Timeout` 控制等待。两种策略的排列顺序决定上限适用于整次查询还是每次尝试。[Failsafe 策略组合](https://failsafe.dev/policies/) · [Failsafe Timeout](https://failsafe.dev/timeout/)

## 怎么接入

1. 使用 [POM](pom.xml) 中的 `dev.failsafe:failsafe:3.3.2`。将只读询价封装成调用，用 `RetryPolicy` 只重试需要重试的错误。本例只处理 `TimeoutExceededException`，最多重试一次，间隔 700 毫秒。[RetryPolicy](https://failsafe.dev/retry/)
2. 整次询价最多等 400 毫秒时，用 `Failsafe.with(timeout, retry).get(lookup)`。外层 `Timeout` 包住尝试和重试等待，到期时取消里面的重试。
3. 每次承运商请求各自最多等 400 毫秒时，用 `Failsafe.with(retry, timeout).get(lookup)`。内层 `Timeout` 把某次超时交给外层 `RetryPolicy`，下一次尝试重新计时。实验给 `Timeout` 启用 `withInterrupt()`，以中断可响应中断的阻塞等待。接入 HTTP 时，可以给 HTTP 客户端本身设置连接和请求超时。[Timeout 中断与组合](https://failsafe.dev/timeout/)

## 怎么运行和验证

使用 JDK 17，从仓库根目录运行。

```sh
./mvnw -B -ntp -f labs/failsafe-carrier-time-budget/pom.xml clean test
```

[JUnit 实验](src/test/java/io/github/middlewarelab/failsafe/CarrierQuoteTimeBudgetTest.java)用同一个只读询价夹具演示两种策略。第一次查询在门闩上等待，下一次查询可以返回 860 分。测试核对实际尝试次数、中断次数和业务结果。

| 组合 | 核对结果 |
| --- | --- |
| `with(timeout, retry)` | 第一次查询被中断，调用抛出 `TimeoutExceededException`，总共尝试 1 次 |
| `with(retry, timeout)` | 第一次查询被中断，重试间隔 700 毫秒后第二次返回 860 分，总共尝试 2 次 |

在 JDK 17.0.16 和 Failsafe 3.3.2 上实测通过。结果由实际 Failsafe 策略和本机可中断的 Java 询价夹具生成。
