# 面单下载收到 200，怎样避免半张、错票和旧版进入待打印队列？

**解决什么业务问题？** 包裹已开单。仓库两个工位同时点击下载，承运方先回了 200 和一个字节。网络慢时客服又换了面单，运单号仍是 `000031`。即使旧文件后来完整到达，也不能再交给打单员。

**建议怎么使用？** 先确认是否已签发，以及能否从可信签发记录拿到固定版本、文件长度和摘要。能拿到、且单机有重试或换版需求时，把下载和入队分开。先在事务外限时、限量收齐正确文件，再锁包裹复核当前签发，按包裹和版本只登记一次。展示运单号相同不足以放行。

| 已有做法 | 适用条件 | 代价与验证范围 |
| --- | --- | --- |
| [只核对小面单是否完整](#small-label) | 正文大小有可靠上限，下游已独立处理版本和重复提交 | 只需 JDK。完整缓冲占内存，单靠此步无法阻止旧版或重复入队 |
| [核对文件后按当前版本入队](#queue) | 两个工位经同一个应用访问同一份库，下载可能跨过换版 | 增加文件存储和短事务，需要所有换版入口遵守同一并发规则。单 JVM 嵌入式 H2 已验证 |
| [工位领取与换版互斥](#claim) | 待打印任务已经存在，重复交付风险高于暂停核查的成本 | 首次领取后不再交付正文，需要另查实际设备作业。已验 H2 锁等待和强停恢复 |
| [先查原承运引用](carrier-create-unknown.md) | 创建请求没有回包，尚未确认是否开单 | 先查清签发结果。不要把创建请求当下载重发 |

若渠道每次会动态生成不同字节，或没有独立证据能把文件绑定到本次签发，先按渠道协议核验或转人工。不要把本次响应自己附带的摘要当成独立证明。真实承运商协议、任意 PDF 内容识别和打印机出纸均未验证。固定模板另见[渲染验码](#qr)。

<a id="small-label"></a>

## 没有重试和换版时，如何确认响应已收齐？

`ofInputStream()` 拿到响应后仍需消费流。对可靠小文件，将剩余预算用于等待完整响应，超时尝试取消，状态和内容都通过才交付。

仓库根运行 `java --add-modules jdk.httpserver labs/jdk-http-label-body-budget/Verify.java`。[流程与输出](../../labs/jdk-http-label-body-budget/README.md) · [小面单对照](../../labs/jdk-http-label-body-budget/Verify.java)。2026-12-07 在 Debian 13、OpenJDK 21.0.13.1 验证，2026-12-22 在 macOS arm64、Corretto 21.0.5 复跑。HTTP/1.1 请求超时设置为 1200 ms，收到首字节后再等 1450 ms 仍未读完。完整响应预算到期后未交付半张面单，另票的 200 也被拒绝。

<a id="queue"></a>

## 两个工位同时下载，或下载期间换了面单怎么办？

1. 签发时保存可信清单。下载时传入不可变的包裹、版本、承运商、签约账号、签发引用、运单号、长度和摘要。使用 [JDK HttpClient 与 H2 事务](../../labs/jdk-http-label-body-budget/LabelQueue.java)，下载期间不占用包裹行锁。
2. 入队和换版共用 [当前签发行](../../labs/jdk-http-label-body-budget/schema.sql) 的锁。先换版，迟到旧任务得到 `STALE`。先入队且尚未领取时，换版会在同一事务将旧任务改成 `VOID`。已领取时阻止换版。重复下载不能重置领取状态。
3. 入队回执丢失先用原清单查库。只在本版仍有效且没有记录时才重新下载。已送往打印机却缺少设备回执要另行核查，不能自动补打。

运行 `sh labs/jdk-http-label-body-budget/verify.sh`。[依赖、接入、命令和结果](../../labs/jdk-http-label-body-budget/README.md#queue) · [执行脚本](../../labs/jdk-http-label-body-budget/verify.sh) · [回环服务、双请求与重开断言](../../labs/jdk-http-label-body-budget/VerifyQueue.java)。

2026-12-22，macOS 26.5 arm64、Corretto 21.0.5、H2 2.4.240 文件库。两次 v2 下载只产生一条待打印记录，换版失败后仍可查原版，成功后新 JVM 只查到一条有效的 v3，逐字节核对 4096 字节正文。实际 HTTP 和 JDBC 联调，使用合成面单和本机回环源站。该命令只验证到入队，未测跨机写入和出纸。

<a id="claim"></a>

## 两个工位抢同一张面单，领取时又有人换版，谁能拿到正文？

**解决什么业务问题？** 待打印表只有一行，两个工位却可能各读一遍。工位拿到旧版后，数据库再改状态也无法收回那份文件。

**建议怎么使用？** 如果宁可暂停核查也不能自动多发一份，用同一把包裹行锁协调领取和换版。工位带原签发清单、工位号和请求号调用 [claim](../../labs/jdk-http-label-body-budget/LabelQueue.java)。锁到后重验签发和库内正文，首次领取在事务提交后才返回字节。

| 实际顺序 | 业务结果 |
| --- | --- |
| 客服先换版 | 旧请求得到 `STALE`，不交付旧正文。新版尚未入队时得到 `EMPTY` |
| 工位先领取 | 原工位拿到一次 `GRANTED`，换版暂停。再次下载不会恢复成待领 |
| 两工位争抢，或原工位没收到应答就重试 | 已领时只返回 `TAKEN` 和首次工位、请求号，不再返回字节 |
| 领取进程在提交附近退出 | 查原签发和任务。未提交可重新争取，已提交须核对原作业，不能自动补打 |

[普通发货任务的租约重领](shipment-task-lease-recovery.md)能阻止旧工位写回过期结果，不能撤回已给出的正文。若业务要求断线后还能自动补打，需另有可信设备作业查询和去重协议。此例没有自动解锁路径，也可能一次都没出纸。

JDK 21、H2 2.4.240，在仓库根运行 `sh labs/jdk-http-label-body-budget/verify.sh --claim`。[接入与输出](../../labs/jdk-http-label-body-budget/README.md#claim) · [观察行锁、核对字节和强停重开](../../labs/jdk-http-label-body-budget/VerifyClaim.java)。2026-12-22 在 macOS arm64 实测双连接争抢、两种换版顺序、错账号、等长错票、提交前后强停。提交前中断后可首领 4096 字节，提交后中断再试不返回正文。未测跨机、设备回执或实际出纸。

相邻问题另见[同号旧包裹的迟到签收](shipment-order-line-allocation.md#scoped-label-identity)与[撤号后导出仍出现旧号](shipment-header-pagination.md#tracking-patches)。

<a id="qr"></a>

## 面单 PDF 完整，二维码却扫出旧版，怎么拦？

**单页单码且码内含签发版本时，在下载校验后、入队前渲染再解码。** [LabelQr.check](../../labs/jdk-http-label-body-budget/LabelQr.java) 将解出的包裹号、运单号和版本与独立签发记录逐字比较。相比只验文件完整性，增加渲染成本，能发现模板填错或空白。只有运单号的码无法区分同号换版，仍需[按签发复核](#queue)。

仅 MATCH 可进入下一步。无法读码、多码或不符时停下核查，换版后重新获取当前文件。重复验码不产生打印任务。实际入队仍需事务和唯一键，不能据此认定设备已打印。

运行 `sh labs/jdk-http-label-body-budget/verify-qr.sh`。[合成样例](../../labs/jdk-http-label-body-budget/VerifyQr.java) · [依赖、命令及结果](../../labs/jdk-http-label-body-budget/README.md#qr)。2026-12-27，OpenJDK 25、PDFBox 3.0.5、ZXing 3.5.3，此组只验合成 PDF 渲染与解码。下载到入队另见[小 PDF 联调](#qr-queue)。

<a id="qr-queue"></a>

## 面单摘要正确但二维码印错，如何阻止进入待打印队列？

**同时核对文件、码和当前签发。** 若签发时就排错了版，文件摘要匹配仍会下载到错码。对于有可信签发清单、单码且不超过 4096 字节的固定 PDF，在 [LabelQueue.fetch](../../labs/jdk-http-label-body-budget/LabelQueue.java) 核对完整字节后调用 [LabelQr.check](../../labs/jdk-http-label-body-budget/LabelQr.java)，再锁包裹检查版本。验码消耗 CPU，放在持锁前。只需核对已有文件时用[独立验码](#qr)。

错码停报该票并核实签发，旧版迟到改查当前版本。提交结果不明先查原包裹和版本，重复下载同一正确票只保留一行。READY 仅表示待打印，小 PDF 领取另见[存量复验](#qr-claim)，基础竞争见[工位互斥](#claim)。

从根运行 `sh labs/jdk-http-label-body-budget/verify-qr.sh`。[回环联调](../../labs/jdk-http-label-body-budget/VerifyQrQueue.java) · [命令和证据](../../labs/jdk-http-label-body-budget/README.md#qr-queue)。2026-12-27，OpenJDK 25、PDFBox 3.0.5、ZXing 3.5.3、H2 2.4.240。错码和迟到版零入队，重开文件库仅见第 4 版。未接承运商或真实打印机。

<a id="qr-claim"></a>

## 开启面单验码前已有待打印任务，怎样避免交出旧错票？

**给所有 PDF 领取入口也配置验码。** 只改下载入口，存量 READY 仍可能包含摘要正确、码却印错的文件。单页单码且不超过 4096 字节时，用 [claim](../../labs/jdk-http-label-body-budget/LabelQueue.java) 读取待领副本，锁外验码，再锁包裹复核版本、领取状态和字节。多一次短事务和渲染，换版无需等验码结束。不能统一升级工位时先暂停领票，隔离存量核查。

验码失败不交付，保留 READY 供核查。确认模板错误时重新签发，勿反复派发同一任务。换版先完成则返回 STALE，其他工位已领取则只返回归属。已提交却未收到文件时先查原作业，不能据此自动重打。

运行 `sh labs/jdk-http-label-body-budget/verify-qr.sh`。[存量与换版测试](../../labs/jdk-http-label-body-budget/VerifyQrQueue.java) · [配置和输出](../../labs/jdk-http-label-body-budget/README.md#qr-claim)。2026-12-27，OpenJDK 25、H2 2.4.240、PDFBox 3.0.5、ZXing 3.5.3。已验单机领取，未验实际打印。
