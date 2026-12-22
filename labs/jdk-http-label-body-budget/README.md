# Java HttpClient：收到了 200，面单下载却还没结束

**解决什么问题？** 仓库查询运单面单时，承运商可以很快返回 HTTP 200 和第一个字节，剩余响应体仍未发送。用 `ofInputStream()` 接收时，响应对象有了不等于面单已到齐；在 JDK 21 的本次 HTTP/1.1 实验中，请求的 `timeout` 没有让后续流式读取按同一时限结束。

**怎么使用？** 将业务预算覆盖到实际消费响应体完成。对有可靠体积上限的小面单，可让 `sendAsync(..., BodyHandlers.ofByteArray())` 返回的原始操作在完整读取后完成，并以剩余业务时长调用 `get`，超时或中断取消操作。到齐后还要校验状态、运单和内容，才能交给打印。不要用本例的全量缓冲接收大小未知或不受信任的大文件；生产需要限制字节数、用有界订阅或流式落临时文件，并确保到期关闭和清理。

有两个下载工位或下载时可能换版，直接看[按当前签发入队](#queue)。只需判断小面单下载是否完成时，继续看下方 JDK 对照。

## 最小接入与数据流

订单发货服务调用承运商接口，载荷是示例文字 `label:000031:000042`（现实可换为带可核对元数据的面单）。源站先返回响应头和第一个字节，然后等待锁存器。代理打印端没等到完整数据就不发起打印；恢复时用全量返回重新生成。

```java
var op = client.sendAsync(request, HttpResponse.BodyHandlers.ofByteArray());
try {
    var response = op.get(remainingMillis, TimeUnit.MILLISECONDS);
    // 校验 HTTP 状态、完整性和运单绑定，使用校验成功的数据。
} catch (TimeoutException | InterruptedException e) {
    op.cancel(true);
    throw e;
}
```

在同一业务调用开始前记录单调时钟时间，把剩余时间传入等待。如果用 `ofInputStream()`，响应 future 可能已经结束：此时不能只取消已结束的 future，应给读取本身建立预算并关闭未用完的流。取消是客户端尝试，不能假定远端已停止处理；涉及创建面单的操作还应按业务幂等策略处理重试。

## 运行与核对

需 JDK 21。没有外部依赖；真实 JDK HttpClient 请求本轮回环 HTTP 源站。

```sh
java --add-modules jdk.httpserver labs/jdk-http-label-body-budget/Verify.java
```

| 验证 | 结果 |
| --- | --- |
| 请求超时设 1200ms，流只发首字节 | 响应头到达，额外等 1450ms 读取仍未完成；释放后拿到完整标签 |
| 给完整响应体设业务截止时间 | 响应头和首字节已发，截止时取消操作，不使用部分内容 |
| HTTP 200、返回其他运单 | 不接受面单 |
| 正确响应到齐 | 接受运单 `000031` 的标签 |

2026-12-07 在 Debian 13、OpenJDK 21.0.13.1 实测，2026-12-22 在 macOS 26.5 arm64、Corretto 21.0.5 复跑[同一例程](Verify.java)。只覆盖 JDK 21、单机 HTTP/1.1 和小载荷，未验证 HTTPS、HTTP/2、代理、远端是否收到取消，也没有调用真实打印机。

官方资料：[JDK 21 BodyHandlers.ofInputStream](https://docs.oracle.com/en/java/javase/21/docs/api/java.net.http/java/net/http/HttpResponse.BodyHandlers.html#ofInputStream())、[HttpClient.sendAsync](https://docs.oracle.com/en/java/javase/21/docs/api/java.net.http/java/net/http/HttpClient.html#sendAsync(java.net.http.HttpRequest,java.net.http.HttpResponse.BodyHandler))、[OpenJDK 21 客户端源码](https://github.com/openjdk/jdk21u/tree/master/src/java.net.http)。

<a id="queue"></a>

## 旧面单迟到、两个工位都点了下载，哪份能进入待打印队列？

**解决什么问题？** 包裹 P7 已签发，换版前后运单号都是 `000031`。仅比较号码会接收迟到的旧面单。即使下载的内容正确，两个工位同时保存也可能留下两份待打印任务。

**建议怎么用？** 对能取得可信签发清单的固定小文件，按[场景取舍](../../docs/scenarios/shipment-label-download.md#queue)把 HTTP 下载放在事务外，把最后的签发复核、去重、保存正文放在同一数据库事务里。这里的队列是 H2 表。示例到待打印为止。

### 接入点

| 位置 | 具体做法 |
| --- | --- |
| 签发服务 | 首次签发建立 [current_issue](schema.sql)。包裹 ID 全局唯一，后续版本严格递增。保存承运商、签约账号、原签发引用、完整运单号、预期长度与 SHA-256。长度和摘要来自独立可信清单，不能从待验下载反推。 |
| 文件下载 | 按原签发引用从可信配置解析 GET 地址，将清单、地址、共享客户端和时限交给 [LabelQueue.fetch](LabelQueue.java)。`Limited` 在交给内存缓冲前累计每批字节，即使没有 Content-Length 也限制为 4096 字节。只接受 200、无 Content-Encoding、长度与摘要均匹配的正文。 |
| 入队 | `withIssue` 按包裹 `SELECT ... FOR UPDATE`，逐项复核签发清单。与当前版不符返回 `STALE`。首次写入完整正文返回 `QUEUED`，主键为包裹和版本。同版已有任务先核对状态和正文，完全一致返回 `REPLAY`，不覆盖冲突行。 |
| 换版 | `publish` 使用相同包裹锁。旧版和同版异文拒绝，同版同内容重放无副作用。高版本先使原待打印行变成 `VOID`，再更新当前签发。两步一同提交或回滚。 |
| 恢复 | 提交结果不明，带原清单调用 `lookup`。若为 `REPLAY` 就读回原结果。若为 `STALE` 则丢弃旧工作，重新获取当前清单。只有当前版 `EMPTY` 才需要重新下载。 |

网络时限使用单调时钟，从构建请求到获取完整响应。去重和入库另有开销，测试的 H2 锁等待上限为 3000 ms。超时或中断会尝试取消原请求。短包、错票和超额都不留半条任务。临时不可用时可在业务预算内退避重试原 GET，重复错票、签发矛盾、库中正文不符则暂停核查。不能因下载失败重建运单。

### 运行与验收

在仓库根运行。需要 JDK 21（含 javac）、sh、curl 和 `sha256sum` 或 `shasum`。[脚本](verify.sh)从 Maven Central 下载 `com.h2database:h2:2.4.240` 并核对 SHA-256。已有同版 JAR 时可用 `H2_JAR=../h2-2.4.240.jar sh labs/jdk-http-label-body-budget/verify.sh` 指定路径。

```sh
sh labs/jdk-http-label-body-budget/verify.sh
```

[VerifyQueue.java](VerifyQueue.java) 在回环随机端口发送真实 HTTP/1.1 分块响应。两个请求都收到响应首字节才放行余下内容。独立 JDBC 连接核对队列行、状态和全部字节。第一个 JVM 正常退出，第二个不启动 HTTP 服务，重开同一文件库核查回执。脚本退出时清理临时数据库、类文件及依赖副本。

**2026-12-22 实测**　macOS 26.5 arm64、Amazon Corretto 21.0.5、H2 2.4.240。在线下载和指定 JAR 均通过。命令应退出 0 并输出以下结果。

```text
short wrong-ticket encoding 503 chunked-4097 stalled-200 -> rows=0
tracking=000031 v1 in flight -> v2 published -> v1 STALE rows=0
v2 concurrent=QUEUED+REPLAY conflict=rejected spool=[2:READY]
rollback=[2:READY] replacement=[2:VOID] downloaded=[2:VOID, 3:READY]
new JVM without HTTP -> v2 rejected v3 REPLAY bytes=4096 ready=1
```

- 第一组含正常结束却少一字节、等长错票、带编码头、503、4097 字节超限，以及发出首字节后停住超过 900 ms。新任务始终为零。
- 第二组让 v1 的下载跨过 v2 发布。两次 v2 下载随后并发完成，待打印任务只有一份。同版异文被拒。
- 第三组临时给当前签发表加检查约束，令 v3 更新在旧任务作废后失败。回滚后 v2 仍可查。撤掉约束重试成功，v2 作废。忽略 v3 的入队返回值，重开库仍能核对刚好 4096 字节的 v3。这里模拟调用方丢失返回值，未强杀数据库进程。

### 使用边界

限单进程嵌入式文件库、可信且不回退的版本来源、合成小文本。示例不解析 PDF、条码或打印版式。大文件需要另做分段存储和清理。此处字节上限只针对单份响应正文，生产还需限制并发和累计存储。

`READY` 表示可供后续核对的任务。真正领取时仍需在同一并发规则下再次检查当前版，协调换版与领取。设备已接收但回执未知时先查打印作业，按审批处理补打或作废。未验证领取、物理出纸次数、真实承运商、跨机锁或数据库灾备。

[OpenJDK 21.0.5 客户端](https://github.com/openjdk/jdk21u/blob/jdk-21.0.5%2B11/src/java.net.http/share/classes/java/net/http/HttpClient.java) · [JDK 21 BodySubscriber](https://docs.oracle.com/en/java/javase/21/docs/api/java.net.http/java/net/http/HttpResponse.BodySubscriber.html) · [H2 行锁与查询](https://h2database.com/html/commands.html#select) · [H2 2.4.240 文件连接示例](https://github.com/h2database/h2database/blob/version-2.4.240/h2/src/docsrc/html/features.html)
