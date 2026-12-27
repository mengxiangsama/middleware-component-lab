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

**建议怎么用？** 对能取得可信签发清单的固定小文件，按[场景取舍](../../docs/scenarios/shipment-label-download.md#queue)把 HTTP 下载放在事务外，把最后的签发复核、去重、保存正文放在同一数据库事务里。这里的队列是 H2 表。默认命令验证到待打印。要处理工位争抢，继续看[领取与换版](#claim)。

### 接入点

| 位置 | 具体做法 |
| --- | --- |
| 签发服务 | 首次签发建立 [current_issue](schema.sql)。包裹 ID 全局唯一，后续版本严格递增。保存承运商、签约账号、原签发引用、完整运单号、预期长度与 SHA-256。长度和摘要来自独立可信清单，不能从待验下载反推。 |
| 文件下载 | 按原签发引用从可信配置解析 GET 地址，将清单、地址、共享客户端和时限交给 [LabelQueue.fetch](LabelQueue.java)。`Limited` 在交给内存缓冲前累计每批字节，即使没有 Content-Length 也限制为 4096 字节。只接受 200、无 Content-Encoding、长度与摘要均匹配的正文。 |
| 入队 | `withIssue` 按包裹 `SELECT ... FOR UPDATE`，逐项复核签发清单。与当前版不符返回 `STALE`。首次写入完整正文返回 `QUEUED`，主键为包裹和版本。同版已有任务先核对状态和正文，待领且完全一致返回 `REPLAY`，已领取且一致返回 `CLAIMED`，不覆盖冲突行。 |
| 换版 | `publish` 使用相同包裹锁。旧版和同版异文拒绝，同版同内容重放无副作用。若已领取则拒绝换版。未领取时，高版本先使原待打印行变成 `VOID`，再更新当前签发。两步一同提交或回滚。 |
| 恢复 | 提交结果不明，带原清单调用 `lookup`。若为 `REPLAY` 就读回原结果。若为 `CLAIMED` 则核对原工位作业。若为 `STALE` 则丢弃旧工作，重新获取当前清单。只有当前版 `EMPTY` 才需要重新下载。 |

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

`READY` 仅表示可申请领取。已有工位领取后，不能只凭队列还在就重印。下方单独验证领取，设备回执、物理出纸和补打审批仍待核查。

[OpenJDK 21.0.5 客户端](https://github.com/openjdk/jdk21u/blob/jdk-21.0.5%2B11/src/java.net.http/share/classes/java/net/http/HttpClient.java) · [JDK 21 BodySubscriber](https://docs.oracle.com/en/java/javase/21/docs/api/java.net.http/java/net/http/HttpResponse.BodySubscriber.html) · [H2 行锁与查询](https://h2database.com/html/commands.html#select) · [H2 2.4.240 文件连接示例](https://github.com/h2database/h2database/blob/version-2.4.240/h2/src/docsrc/html/features.html)

<a id="claim"></a>

## 只有一行待打印任务，两个工位怎么还可能各拿一份？

**解决什么问题？** 入队时的主键能拦住重复插入。两个工位若都先查 `READY` 再打印，仍可能各自读到正文。客服此时换版，还可能让旧正文留在工位、新版重新入队。

**建议怎么用？** 如果错贴、重复贴单的代价大于停下来核查的代价，让领取和换版锁同一条包裹签发记录。只在首次领取提交成功后向调用方返回正文。此后保留工位和请求号，冻结后续换版。这个选择可能导致**一次也没有打印**，适合能人工查作业的流程。参见[场景选择和恢复边界](../../docs/scenarios/shipment-label-download.md#claim)。

### 接到出库工位

复用上方的签发清单与 [H2 表](schema.sql)。`spool` 只在 `CLAIMED` 时保存工位和请求号。示例从空库建表，未提供旧库在线迁移。旧版写入代码不检查领取状态，部署时须让所有入口遵循同一规则。不要允许工位绕过服务读正文。

1. 工位服务验证权限，使用原签发清单和本次操作的稳定请求号调用 [LabelQueue.claim](LabelQueue.java)。工位身份取自可信上下文。任务按包裹和签发版本唯一，不能靠换请求号再领。
2. `withIssue` 先锁 `current_issue`。锁到后复核完整清单，不能只比运单号。再读库内正文，核对长度和摘要。等长错票也拒绝，先查签发和存储，不能自动修成可领。
3. `READY` 条件更新必须恰好改一行，工位和请求号一起提交。只允许 `GRANTED` 分支消费这一次返回的字节。事务里没有设备调用。不得把带字节的首次响应缓存成可重放的领取回执。

| 调用结果 | 工位拿到什么 | 如何处理 |
| --- | --- | --- |
| `GRANTED` | 当前版正文和首次领取凭据 | 只有这个返回值可进入后续设备流程。样例只核对字节 |
| `TAKEN` | 原工位和请求号，正文为空 | 同工位重试、其他工位接手都先核查原作业 |
| `STALE` | 无正文 | 清单不匹配，重新核对当前签发与账号 |
| `EMPTY` | 无正文 | 当前版尚未入队，回到原签发的下载步骤 |

**换版与恢复。** 换版先提交，旧版领取会在拿到锁后发现签发已变。领取先提交，`publish` 对新版本抛出 `ClaimInProgress`，原签发保持不变。重新下载同一版也只返回 `CLAIMED`。领取请求结果未知时，用原清单查 `lookup`，确认仍是当前可领行才重试。重试仍须走同一个领取入口。若已领取，先核对工位、请求号和外部作业记录，不能根据失联时长清空领取者。查看不到权威状态时暂停。

### 验证两种提交顺序和两次进程中断

沿用 JDK 21、H2 2.4.240 和[运行脚本](verify.sh)。在仓库根执行。可沿用 `H2_JAR` 指向本地依赖。

```sh
sh labs/jdk-http-label-body-budget/verify.sh --claim
```

先执行原有回环 HTTP 下载和重开测试。数据库正常关闭后，每个领取用例使用独立副本，初始都是 v2 已作废、v3 待领，运单号 `000031`。以下设置和触发器仅作用于临时副本。

- [VerifyClaim.java](VerifyClaim.java) 的测试触发器让第一个写入者在提交前停住。独立观察连接从 `INFORMATION_SCHEMA.SESSIONS` 读到第二个会话的 `BLOCKER_ID` 与首个会话匹配，并确认它正在等签发行的 `FOR UPDATE`，才放行。所有竞争均使用不同 JDBC 连接。
- 强停用例显式设置 `WRITE_DELAY 0`，保持观察连接打开。测试专用 JVM 分别在更新后未提交、提交并核对返回值但尚未调用设备时执行 `Runtime.halt`。脚本检查退出码分别为 71 和 72，再启动新 JVM 重开原副本。未模拟机器断电或存储丢写。
- 2026-12-22，macOS 26.5 arm64、Amazon Corretto 21.0.5、H2 2.4.240，联网下载和本地 JAR 均通过。命令退出 0，除原有结果外核对以下输出。

```text
replace-first wait=observed v3=STALE v4=EMPTY bytes=0
claim-first wait=observed grants=1 owner=desk-A replayBytes=0 replacement=blocked
two-desks wait=observed grants=1 owner=desk-A replayBytes=0 replacement=blocked
wrong-account=STALE equal-size-corruption=rejected owner=none
halt-before-commit -> READY -> first grant=4096
halt-after-commit -> CLAIMED owner=desk-A replayBytes=0 review-required
```

提交前中断后仍能首领完整 4096 字节。提交后中断即使设备从未收到正文，也不会自动交付第二份。已领取的合成任务停在待核查状态。未验证打印机、补打审批、已领取任务解锁、历史数据丢失或跨机接管。

[H2 行锁](https://h2database.com/html/commands.html#select) · [写入延迟](https://h2database.com/html/commands.html#set_write_delay) · [H2 2.4.240 会话表](https://github.com/h2database/h2database/blob/version-2.4.240/h2/src/main/org/h2/table/InformationSchemaTable.java) · [官方触发器示例](https://github.com/h2database/h2database/blob/version-2.4.240/h2/src/test/org/h2/samples/TriggerSample.java) · [OpenJDK 21.0.5 Runtime](https://github.com/openjdk/jdk21u/blob/jdk-21.0.5%2B11/src/java.base/share/classes/java/lang/Runtime.java)

<a id="qr"></a>

## 文件收齐后如何发现面单二维码填错？

[面单入队前](../../docs/scenarios/shipment-label-download.md#qr)若渠道约定单页、单个普通 QR 且码内有版本，可在事务外调用 [LabelQr.check](LabelQr.java)。示例约定 `LABEL:P42:000031:2`，包裹号 P42、运单号 000031 和签发版本 2 均由可信记录传入。运单号保留前导零。仅有文件长度或码内不带版本时不得推断签发身份。

1. PDFBox 加载不超过 1 MiB 的小文件，检查未加密、单页、UserUnit 为 1、裁剪框每边不超过 432 点。以 144 dpi 渲染第一页。这里只接收可信模板，字节和尺寸限制不能保证任意 PDF 的解码资源可控。生产需隔离解析进程并限制时间与内存。
2. ZXing 从渲染像素读取 QR。只接受恰好解出一个且内容完全匹配的结果。多码检查只覆盖能解出的码，不能证明页面没有其他损坏码。多码版式、分段码或仅含运单号的模板需要另定规则。
3. 无法解析、超时或任何非 MATCH 结果均不入队。按签发记录核实并重新获取文件，避免原样反复重试。通过后绑定同一份字节，入队时复核当前版本。原文本入口不验码，小 PDF 需要[显式启用校验](#qr-queue)。

仓库根运行[脚本](verify-qr.sh)，需要 JDK 21 以上、curl、sha256sum 或 shasum。脚本临时下载并核对 PDFBox App 3.0.5、ZXing Core 3.5.3 和联调用的 H2 2.4.240。[验证程序](VerifyQr.java)用 ZXing 生成测试码，由 PDFBox 写入 PDF，保存后从字节重新加载并渲染。

```sh
sh labs/jdk-http-label-body-budget/verify-qr.sh
```

2026-12-27，macOS 26.5 arm64、OpenJDK 25，两次独立运行末行一致。

```text
PDF 144dpi: match=2 wrong-issue=3 blank=blocked two-codes=blocked two-pages=blocked
```

同一正确文件先后两次通过。中间分别拒绝同号旧版、另一包裹、丢失前导零、空白页、正确码旁另有错码、双页。未验证真实渠道、文字地址、实体打印质量或扫码枪。

[PDFBox 渲染](https://raw.githubusercontent.com/apache/pdfbox/3.0.5/pdfbox/src/main/java/org/apache/pdfbox/rendering/PDFRenderer.java) · [插图示例](https://raw.githubusercontent.com/apache/pdfbox/3.0.5/examples/src/main/java/org/apache/pdfbox/examples/pdmodel/AddImageToPDF.java) · [ZXing 多码读取](https://raw.githubusercontent.com/zxing/zxing/zxing-3.5.3/core/src/main/java/com/google/zxing/multi/qrcode/QRCodeMultiReader.java) · [PDFBox 加载接口](https://pdfbox.apache.org/3.0/migration.html)

<a id="qr-queue"></a>

## 如何让完整但印错码的 PDF 在入队前停下？

[面单下载](../../docs/scenarios/shipment-label-download.md#qr-queue)的签发清单来自独立记录。若业务要求核对纸面二维码，在所有 PDF 写入入口使用 [VerifyQrQueue](VerifyQrQueue.java) 中的 `new LabelQueue(url, VerifyQrQueue::verifyCode)`。默认单参数构造仅沿用文本路径的摘要校验，不能混用。下载入口不会补验已存在的记录，参见[领取前复验](#qr-claim)。

1. 复用 [分块响应](VerifyQueue.java)，JDK HttpClient 按 4096 字节硬上限接收无内容编码的正文。此上限比单独验码严格。不要仅扩大代码常量，[表结构](schema.sql)也限制长度。
2. [fetch](LabelQueue.java) 先检查状态、长度和摘要，再将副本交给 PDFBox 和 ZXing。非 MATCH 或解析异常停止，不写 READY。原字节留给入队使用。下载时限不包含渲染与数据库等待，生产还需独立限制这些步骤。
3. H2 事务锁住包裹并复核签发，再按包裹和版本去重。网络中断后可查 lookup，只有同一签发仍有效且为空时才重试原下载。码与签发矛盾时核实并重新签发，避免重复下载同一错误文件。

沿用上节依赖，从仓库根运行。第一条包含独立验码和 PDF 联调，第二条回归原文本领取与强停恢复。

```sh
sh labs/jdk-http-label-body-budget/verify-qr.sh
sh labs/jdk-http-label-body-budget/verify.sh --claim
```

2026-12-27，macOS 26.5 arm64、OpenJDK 25、PDFBox 3.0.5、ZXing 3.5.3、H2 2.4.240。两次独立回环联调末行一致。

```text
HTTP PDF: wrong-QR=EMPTY late=STALE current=QUEUED retry=REPLAY reopen=1 READY v4
```

第 2 版的摘要对应收到的文件，码却是第 1 版。第 3 版发出首字节后发布同号第 4 版，再放行其余字节。两次拒绝后表为空。第 4 版下载两次，关闭重开后通过 `SELECT parcel,rev,state,payload FROM spool` 核对唯一行 P7、4、READY 以及完整字节。合成单页、单 JVM 文件库，该入队步骤未验领取、出纸或多机部署。

[H2 锁定读取源码](https://raw.githubusercontent.com/h2database/h2database/version-2.4.240/h2/src/main/org/h2/command/query/Select.java)

<a id="qr-claim"></a>

## 怎样拦住旧入口写入的错码面单？

[存量面单](../../docs/scenarios/shipment-label-download.md#qr-claim)需要在交付前再次核对。沿用上节依赖，下载与领取都使用 `new LabelQueue(url, VerifyQrQueue::verifyCode)`。单参数构造保留给原文本示例，它只核对摘要，不提供二维码检查。测试刻意用它写入一份旧数据。

1. [claim](LabelQueue.java) 首次锁包裹读取当前 READY 正文，提交读取事务后再渲染副本。非当前签发、无记录、已有领取人直接返回，不向调用方暴露正文。
2. 验码异常不改领取状态。检查异常原因，错码转人工且暂停该票自动重试，不能把所有 SQLException 都当作锁冲突。示例没有自动隔离调度器。
3. 通过后再次锁定，核对签发、状态和完整字节，提交领取后才返回正文。同一工位重试也只得归属。真实打印结果仍需另查。

仓库根运行 `sh labs/jdk-http-label-body-budget/verify-qr.sh`。[legacy](VerifyQrQueue.java) 在第 4 版验码后阻塞工作线程，另一连接发布第 5 版。旧领取恢复后无正文。随后让旧入口把印着第 4 版的文件按第 5 版登记，摘要匹配，领取验码失败且任务仍待领。发布第 6 版后重新下载，首次领取字节与签发文件相同，重试无正文。

2026-12-27，macOS 26.5 arm64、OpenJDK 25、PDFBox 3.0.5、ZXing 3.5.3、H2 2.4.240。两次独立运行末行一致。

```text
claim: replaced-after-check=STALE legacy-wrong-QR=blocked reissued=GRANTED retry=TAKEN bytes=0
```

另用 `sh labs/jdk-http-label-body-budget/verify.sh --claim` 回归文本工位竞争与提交前后退出。未验证 PDF 渲染进程崩溃、真实设备或跨机恢复。
