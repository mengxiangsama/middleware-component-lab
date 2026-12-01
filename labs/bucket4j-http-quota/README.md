# Bucket4j + Java HTTP 门店报价限流

## 在项目中解决什么问题

一家门店短时间内大量查价，报价服务需要限制它的调用量，同时让其他门店继续查价。Bucket4j 给每家门店单独维护令牌。请求消耗一个令牌，额度用完就通过 HTTP 429 告知客户端多久后再试。

## 怎么使用

1. 在 JDK 17 的 Maven 项目中加入 `com.bucket4j:bucket4j_jdk17-core:8.23.0`。应用启动或登记门店时创建桶。实验为两家门店分别配置容量 3，使用 `refillGreedy(3, Duration.ofSeconds(6))`，满桶时可突发处理 3 次，之后每 2 秒补 1 个令牌。[Maven 配置](pom.xml) · [Bucket4j 示例](https://github.com/bucket4j/bucket4j/tree/8.23.0)
2. 从当前已确认的门店标识找到对应的桶。在报价业务前调用 `tryConsumeAndReturnRemaining(1)`。消耗成功就执行报价，额度不足则返回 `429 Too Many Requests`。实验用 Java HTTP Server 暴露 `GET /shops/{shop}/quotes`。[服务代码](src/main/java/io/github/middlewarelab/quota/ShopQuotaServer.java) · [429 定义](https://www.rfc-editor.org/rfc/rfc6585.html#section-4)
3. 额度不足时，从 `ConsumptionProbe.getNanosToWaitForRefill()` 读取为这次请求补齐令牌的等待时长。把纳秒向上取整为秒，并写入 `Retry-After`。客户端重试时仍按届时可用的额度判断。[等待时间源码](https://github.com/bucket4j/bucket4j/blob/8.23.0/bucket4j-core/src/main/java/io/github/bucket4j/ConsumptionProbe.java) · [Retry-After 定义](https://www.rfc-editor.org/rfc/rfc9110.html#section-10.2.3)

这个例子在单个 Java 进程内保存额度。多个实例需要共用供应商总额度时，可以运行 [Redisson + Valkey 全局限流](../redisson-shared-rate/README.md)。

## 怎么运行和验证

从仓库根目录运行集成测试。服务只监听本机随机端口，Java HttpClient 发出实际请求，测试用可控制的单调时钟推进令牌桶时间。

```sh
./mvnw -B -ntp -f labs/bucket4j-http-quota/pom.xml clean verify
```

| 操作 | 预期结果 |
| --- | --- |
| `shop-a` 连续查价四次 | 前三次返回 200，第四次返回 429，`Retry-After: 2`。 |
| 此时由 `shop-b` 查价 | 返回 200。 |
| 时钟推进到 1.999 秒 | `shop-a` 仍返回 429，`Retry-After: 1`。 |
| 时钟推进到 2 秒 | `shop-a` 一次调用恢复到 200，紧接着再次返回 429，等待 2 秒。 |
| 时钟冻结，向同一满桶并发发送 8 次查价 | 3 次返回 200，5 次返回 429，等待时间均为 2 秒。 |

2026-12-01 在 macOS 26.5 ARM64、OpenJDK 17.0.16 上运行，[三项集成测试](src/test/java/io/github/middlewarelab/quota/ShopQuotaServerTest.java)均通过，另核对未知门店返回 404。

## 官方资料

- [Bucket4j 8.23.0 发行记录](https://github.com/bucket4j/bucket4j/releases/tag/8.23.0)
- [Bucket4j 令牌桶 API](https://github.com/bucket4j/bucket4j/blob/8.23.0/bucket4j-core/src/main/java/io/github/bucket4j/Bucket.java)
- [Bucket4j TimeMeter](https://github.com/bucket4j/bucket4j/blob/8.23.0/bucket4j-core/src/main/java/io/github/bucket4j/TimeMeter.java)
