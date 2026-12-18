# JDK HTTP + H2：库存请求丢响应后只预留一次

## 解决什么问题，怎么使用

下单预留 A 两件库存，客户端没拿到结果。再查库存是 5 件、版本 18，既可能是 A 已提交，也可能是 A 回滚后另一笔 B 先扣了两件。不能只用库存或 ETag 猜 A 是否成功。让客户端给这次业务请求一个稳定的 ID，数据库同一事务写库存和成功回执。重试先核对 ID 和原请求内容，再决定返回回执还是按新版库存尝试写入。

两个请求同时在途或等锁超时，先看[同号重试与回执对照](#http-reservation)。在仓库根目录运行，需 JDK 21、sha256sum 或 shasum，默认用 curl 访问 Maven Central。

```sh
sh labs/jdk-http-h2-reservation-replay/verify.sh
```

脚本默认独立下载 H2 2.3.232，起真实回环 HTTP 服务和独立 H2 文件库。测试结束清理 JAR 和数据库文件，不需要 Docker 或共享 Maven 缓存。

## 在哪里接入

1. Java 客户端 GET 同一 SKU 的库存 URI 获取数量和强 ETag，例如 `/stock/SKU-A` 的 7 件、`"17"`；POST 到这 URI，带 `Idempotency-Key: R-A`、`If-Match: "17"` 和数量 `2`。操作重试沿用同一 ID、SKU 和数量。不要把每次可能刷新的版本写入业务请求指纹。此例数量用最小的纯文本载荷。
2. HTTP 服务拿到请求后，用 JDBC 在数据库事务内锁定本例的单租户保护行。已有相同 ID 则核对 SKU、数量并返回原成功凭据，内容不同返回 409。原成功凭据表示该笔操作发生时的结果，不冒充当前库存 ETag。未成功过的请求才检查 `If-Match`：缺少条件返回 428，版本过期返回 412，库存不足不写入。这里只支持单个强版本标签，不实现通用标签列表和通配符。
3. 库存变更和成功回执一起提交。有回滚则两者都不留。客户端拿不准时复用请求 ID，而非创建新订单；若旧版本被拒且业务仍允许，再重读并用同一 ID 重试。应用实际接入时应使用认证租户和操作作为 ID 作用域，提交成功后才回复。当前单租户锁便于展示原子性，不能当高吞吐设计；生产数据库需单测锁范围、约束竞争、死锁和保留期。

## 如何核对业务结果

| 实际 HTTP / 数据库存续顺序 | 两种历史客户端读到 | 同一个 R-A 的重试 |
| --- | --- | --- |
| A 提交后直接关闭连接，不发送 HTTP 响应；重新启动 HTTP 服务 | 5 件 / 版本 18 | 旧版本和新版本都返回原回执，库仍为 5，仅 1 条回执 |
| A 在事务内写入两表后回滚，B 扣了 2 件 | 5 件 / 版本 18 | 旧版本 412；重读再送才扣到 3，随后重复请求不再扣 |

用独立 JDBC 连接核对回执；同 ID 改数量或 SKU 均拒绝。以上两组验证本机 HTTP、同一 H2 文件在服务重启后保留和串行故障顺序。没有验证跨进程故障恢复、吞吐、MySQL 或线上库存 API。

[HTTP If-Match 语义](https://www.rfc-editor.org/rfc/rfc9110.html#section-13.1.1) · [OpenJDK HttpExchange](https://docs.oracle.com/en/java/javase/21/docs/api/jdk.httpserver/com/sun/net/httpserver/HttpExchange.html) · [H2 事务和锁](https://h2database.github.io/html/features.html#locking) · [H2 2.3.232 源码](https://github.com/h2database/h2database/tree/version-2.3.232)

<a id="http-reservation"></a>
## 重试超时，怎样区分原请求仍在等待和第一次尝试失败？

**建议先保留原预留号。** 订单调用库存服务时，每次业务预留只分配一个号。丢响应、连接断开或收到 `503 reservation-busy` 时，保留 SKU 和件数，退避后带原号重试。此刻读到 7 件且没有回执，原请求仍可能在另一个连接里等待。换号有重复扣货风险，直接发释放请求也可能多还库存。

在 [Verify.java](Verify.java) 中按以下顺序接入。

1. `start` 在回环临时端口处理请求。客户端 `request` 从 GET 取得强 ETag，将它与请求号分别放在 POST 的 `If-Match`、`Idempotency-Key`。本例为两个并发调用分配独立服务线程，部署时需鉴权、限流和限制并发数。
2. `reserve` 先锁保护行，再按号查成功回执。同号同内容返回当时的余量和版本，不带响应 ETag。即使客户端刷新了版本，这笔历史预留也不会再执行。同号改件数或商品返回 `409 request-id-payload-conflict`，停止重试并核对输入。
3. 没有成功回执时才校验版本与可用量。412 要重新 GET 并判断业务是否仍允许，缺货 409 停止本次争抢。这里只记录成功，缺货没有占号，不能保证补货后旧拒绝仍然有效。若要求异步缺货终态，比较[消息接管](../../docs/scenarios/checkout-stock-reservation.md#worker-recovery)。
4. H2 提交前遇到锁超时 50200 且回滚成功才映射为上述 503。提交或回滚异常仍按结果未知处理。设重试上限，耗尽后按号核实订单与库存流水。确认确需撤销时另做可去重的释放，本例未实现释放。不要在重试窗口内清除回执。

### 本机核对

在仓库根运行上方命令。已有 H2 2.3.232 时也可将 `H2_JAR` 指向本地文件，运行同一脚本。两条路径均先在临时目录核对固定 SHA-256。2026-12-19 在 macOS 26.5 arm64、OpenJDK 21.0.5、H2 2.3.232 文件库实测，原先丢回复与回滚两组仍通过。

`race` 用第三个连接拿住保护行，`awaitBlocked` 从 `INFORMATION_SCHEMA.SESSIONS` 读到两条 `BLOCKER_ID` 指向该连接后才解锁。三组分别使用空回执表，不预设先到者。

| 输入 | 两个 HTTP 结果 | 另连数据库核对 |
| --- | --- | --- |
| 同号都扣 2 件，起始 7 件 | 两次 201，正文相同 | 5 件，版本 18，只有一份 2 件回执 |
| 同号分别扣 2、3 件 | 一次 201，一次内容冲突 409 | 本次独立读回为扣 3 剩 4，扣 2 剩 5 也是合法结果。仅赢家留回执 |
| 异号同抢最后 1 件 | 201 和 412，败者重读后再试缺货 409 | 0 件，版本 18，只有赢家的回执 |

`busy`、`pending` 分别持有商品行锁。前者仅一次申请，在更新时等锁超时。后者原请求持有保护行，重试在保护行等锁超时。短等待连接为 250 毫秒，长等待连接为 8 秒。两次 503 后都能读到同样的已提交数据。

```text
blocked=2 each: duplicate 201/201; conflict 201/409; last unit 201/412 then 409; one receipt each
first attempt=503: 7/v17, no receipt; same ID after unlock=5/v18; one receipt
retry=503 while original pending: 7/v17, no receipt; A replay=5/v18 without ETag; GET=3/v19; two receipts
```

在 `pending` 解锁后，A 成功，再由 B 扣两件。A 用版本 17 或 19 重放都得到 `reserved:5/v18`。GET 才能读当前余量。脚本结束会删除数据库。若需逐行复查，使用同一份已核验的 JAR，设好绝对路径 `H2_JAR` 后从仓库根执行下列命令。只在独立临时目录建库。

```sh
(
  set -eu
  work=$(mktemp -d)
  trap 'rm -rf -- "$work"' EXIT
  java --add-modules jdk.httpserver --class-path "$H2_JAR" labs/jdk-http-h2-reservation-replay/Verify.java "$work"
  java -cp "$H2_JAR" org.h2.tools.Shell -url "jdbc:h2:file:$work/pending;IFEXISTS=TRUE;ACCESS_MODE_DATA=r" \
    -user sa -password '' -sql "SELECT sku, qty, ver FROM stock WHERE sku='SKU-A'; SELECT req, sku, units, remaining, ver FROM receipt ORDER BY req"
)
```

另起 JVM 只读核对，`stock` 为 SKU-A、3、19。按号排序的回执为 R-A、SKU-A、2、5、18 和 R-B、SKU-A、2、3、19。把服务改回串行、把回执改为当前库存或改变锁超时响应码等隔离反例均被检出。仅验同进程、同一 H2 文件库、单租户与单 SKU 的同步预留。未验进程强停、掉电、多副本、支付或跨库建单。单租户保护行会阻塞无关商品。

[业务选型](../../docs/scenarios/checkout-stock-reservation.md#http-reservation) · [JDK 21 执行器](https://docs.oracle.com/en/java/javase/21/docs/api/jdk.httpserver/com/sun/net/httpserver/HttpServer.html) · [H2 锁超时](https://h2database.github.io/html/commands.html#set_lock_timeout) · [H2 50200](https://github.com/h2database/h2database/blob/version-2.3.232/h2/src/main/org/h2/api/ErrorCode.java) · [会话阻塞字段](https://github.com/h2database/h2database/blob/version-2.3.232/h2/src/main/org/h2/table/InformationSchemaTable.java)
