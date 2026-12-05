# JDK HTTP + H2：库存请求丢响应后只预留一次

## 解决什么问题，怎么使用

下单预留 A 两件库存，客户端没拿到结果。再查库存是 5 件、版本 18，既可能是 A 已提交，也可能是 A 回滚后另一笔 B 先扣了两件。不能只用库存或 ETag 猜 A 是否成功。让客户端给这次业务请求一个稳定的 ID，数据库同一事务写库存和成功回执。重试先核对 ID 和原请求内容，再决定返回回执还是按新版库存尝试写入。

在仓库根目录运行，需 JDK 21、curl、sha1sum 和 Maven Central 网络：

```sh
sh labs/jdk-http-h2-reservation-replay/verify.sh
```

脚本独立下载 H2 2.3.232，起真实回环 HTTP 服务和独立 H2 文件库。测试结束清理 JAR 和数据库文件，不需要 Docker 或共享 Maven 缓存。

## 在哪里接入

1. Java 客户端 GET 同一 SKU 的库存 URI 获取数量和强 ETag，例如 `/stock/SKU-A` 的 7 件、`"17"`；POST 到这 URI，带 `Idempotency-Key: R-A`、`If-Match: "17"` 和数量 `2`。操作重试沿用同一 ID、SKU 和数量。不要把每次可能刷新的版本写入业务请求指纹。此例数量用最小的纯文本载荷。
2. HTTP 服务拿到请求后，用 JDBC 在数据库事务内锁定本例的单租户保护行。已有相同 ID 则核对 SKU、数量并返回原成功凭据，内容不同返回 409。原成功凭据表示该笔操作发生时的结果，不冒充当前库存 ETag。未成功过的请求才检查 `If-Match`：缺少条件返回 428，版本过期返回 412，库存不足不写入。这里只支持单个强版本标签，不实现通用标签列表和通配符。
3. 库存变更和成功回执一起提交。有回滚则两者都不留。客户端拿不准时复用请求 ID，而非创建新订单；若旧版本被拒且业务仍允许，再重读并用同一 ID 重试。应用实际接入时应使用认证租户和操作作为 ID 作用域，提交成功后才回复。当前单租户锁便于展示原子性，不能当高吞吐设计；生产数据库需单测锁范围、约束竞争、死锁和保留期。

## 如何核对业务结果

| 实际 HTTP / 数据库存续顺序 | 两种历史客户端读到 | 同一个 R-A 的重试 |
| --- | --- | --- |
| A 提交后直接关闭连接，不发送 HTTP 响应；重新启动 HTTP 服务 | 5 件 / 版本 18 | 旧版本和新版本都返回原回执，库仍为 5，仅 1 条回执 |
| A 在事务内写入两表后回滚，B 扣了 2 件 | 5 件 / 版本 18 | 旧版本 412；重读再送才扣到 3，随后重复请求不再扣 |

用独立 JDBC 连接核对回执；同 ID 改数量或 SKU 均拒绝。这里验证的是本机 HTTP、同一 H2 文件在服务重启后保留和串行故障顺序。没有验证跨进程故障恢复、吞吐、MySQL 或线上库存 API。

[HTTP If-Match 语义](https://www.rfc-editor.org/rfc/rfc9110.html#section-13.1.1) · [OpenJDK HttpExchange](https://docs.oracle.com/en/java/javase/21/docs/api/jdk.httpserver/com/sun/net/httpserver/HttpExchange.html) · [H2 事务和锁](https://h2database.github.io/html/features.html#locking) · [H2 2.3.232 源码](https://github.com/h2database/h2database/tree/version-2.3.232)
