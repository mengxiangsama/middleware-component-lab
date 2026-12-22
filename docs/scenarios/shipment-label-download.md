# 面单下载收到 200，怎样避免半张、错票和旧版进入待打印队列？

**解决什么业务问题？** 包裹已开单。仓库两个工位同时点击下载，承运方先回了 200 和一个字节。网络慢时客服又换了面单，运单号仍是 `000031`。即使旧文件后来完整到达，也不能再交给打单员。

**建议怎么使用？** 先确认是否已签发，以及能否从可信签发记录拿到固定版本、文件长度和摘要。能拿到、且单机有重试或换版需求时，把下载和入队分开。先在事务外限时、限量收齐正确文件，再锁包裹复核当前签发，按包裹和版本只登记一次。展示运单号相同不足以放行。

| 已有做法 | 适用条件 | 代价与验证范围 |
| --- | --- | --- |
| [只核对小面单是否完整](#small-label) | 正文大小有可靠上限，下游已独立处理版本和重复提交 | 只需 JDK。完整缓冲占内存，单靠此步无法阻止旧版或重复入队 |
| [核对文件后按当前版本入队](#queue) | 两个工位经同一个应用访问同一份库，下载可能跨过换版 | 增加文件存储和短事务，需要所有换版入口遵守同一并发规则。单 JVM 嵌入式 H2 已验证 |
| [先查原承运引用](carrier-create-unknown.md) | 创建请求没有回包，尚未确认是否开单 | 先查清签发结果。不要把创建请求当下载重发 |

若渠道每次会动态生成不同字节，或没有独立证据能把文件绑定到本次签发，先按渠道协议核验或转人工。不要把本次响应自己附带的摘要当成独立证明。真实承运商协议、PDF 内容识别和打印机出纸均未验证。

<a id="small-label"></a>

## 没有重试和换版时，如何确认响应已收齐？

`ofInputStream()` 拿到响应后仍需消费流。对可靠小文件，将剩余预算用于等待完整响应，超时尝试取消，状态和内容都通过才交付。

仓库根运行 `java --add-modules jdk.httpserver labs/jdk-http-label-body-budget/Verify.java`。[流程与输出](../../labs/jdk-http-label-body-budget/README.md) · [小面单对照](../../labs/jdk-http-label-body-budget/Verify.java)。2026-12-07 在 Debian 13、OpenJDK 21.0.13.1 验证，2026-12-22 在 macOS arm64、Corretto 21.0.5 复跑。HTTP/1.1 请求超时设置为 1200 ms，收到首字节后再等 1450 ms 仍未读完。完整响应预算到期后未交付半张面单，另票的 200 也被拒绝。

<a id="queue"></a>

## 两个工位同时下载，或下载期间换了面单怎么办？

1. 签发时保存可信清单。下载时传入不可变的包裹、版本、承运商、签约账号、签发引用、运单号、长度和摘要。使用 [JDK HttpClient 与 H2 事务](../../labs/jdk-http-label-body-budget/LabelQueue.java)，下载期间不占用包裹行锁。
2. 入队和换版共用 [当前签发行](../../labs/jdk-http-label-body-budget/schema.sql) 的锁。先换版，迟到旧任务得到 `STALE`。先入队，再换版，旧任务在同一事务变成 `VOID`。同版重复下载读回原结果。
3. 入队回执丢失先用原清单查库。只在本版仍有效且没有记录时才重新下载。已送往打印机却缺少设备回执要另行核查，不能自动补打。

运行 `sh labs/jdk-http-label-body-budget/verify.sh`。[依赖、接入、命令和结果](../../labs/jdk-http-label-body-budget/README.md#queue) · [执行脚本](../../labs/jdk-http-label-body-budget/verify.sh) · [回环服务、双请求与重开断言](../../labs/jdk-http-label-body-budget/VerifyQueue.java)。

2026-12-22，macOS 26.5 arm64、Corretto 21.0.5、H2 2.4.240 文件库。两次 v2 下载只产生一条待打印记录，换版失败后仍可查原版，成功后新 JVM 只查到一条有效的 v3，逐字节核对 4096 字节正文。实际 HTTP 和 JDBC 联调，使用合成面单和本机回环源站。未测跨机写入、领取和出纸。

相邻问题另见[同号旧包裹的迟到签收](shipment-order-line-allocation.md#scoped-label-identity)与[撤号后导出仍出现旧号](shipment-header-pagination.md#tracking-patches)。
