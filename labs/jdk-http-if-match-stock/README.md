# JDK HTTP：用 If-Match 阻止库存覆盖

## 解决什么问题，怎么使用

两个作业都读到某个 SKU 有 7 件。A 预留 2 件，写入 5。B 原先要预留 1 件，若直接把旧计算结果 6 写回，会把 A 的预留覆盖掉。这里不用 Dapr，直接在 HTTP 契约里用 `ETag` 表示库存版本，写入带 `If-Match`。版本没变才写。

需要 JDK 21，无额外依赖。在仓库根目录运行：

```sh
java --add-modules jdk.httpserver labs/jdk-http-if-match-stock/Verify.java
```

## 接入步骤

1. GET 返回当前可用量与强 `ETag`（带引号，不以 `W/` 开头），客户端保留原值。
2. PUT 发送该版本和基于它计算的新状态，服务端在一个原子更新中比较版本并写入。本例使用单 JVM 锁；生产例如使用带预期版本的 SQL 条件更新，不能在共享库上把读版本与写状态分成两条不受保护的操作。
3. 此接口约定没有条件为 428，旧版本条件为 412，不修改状态。客户端遇 412 应重读并重新验证数量，然后决定是否重试，不能直接改用新版本重发旧结果。真实库存预留还需订单级幂等及库存下限校验，响应丢失不能简单重做扣减。
4. 实验端点只接受一个强版本标签，不支持通用 HTTP 接口中的标签列表或通配符语法。公开 GET 缓存的再验证通常是 `If-None-Match`，不是这里对写操作的前置条件。

用两个真实 JDK HTTP 客户端核对：同时读到 7，A 写 5；B 无版本是 428、旧版本是 412；重读 5 后再正确写成 4。验证使用回环 HTTP 和固定的交错顺序，不覆盖分布式存储、真实并发压力或订单持久化。

[HTTP If-Match 规范](https://www.rfc-editor.org/rfc/rfc9110.html#section-13.1.1) · [HTTP 428](https://www.rfc-editor.org/rfc/rfc6585.html#section-3) · [OpenJDK HttpServer](https://github.com/openjdk/jdk21u/blob/master/src/jdk.httpserver/share/classes/com/sun/net/httpserver/HttpServer.java)
