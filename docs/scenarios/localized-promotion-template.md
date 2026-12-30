# 活动提示热更新：模板有错时保留上版

**解决什么问题？** 活动页面新文案能加载，但印尼语消费门槛提示把花括号直接展示给用户、漏掉剩余金额，或按服务端默认格式显示小数。

**建议怎么用？** 热更新先按明确的参数契约校验整份语言包，再一次切换；用请求语言格式化金额。业务服务保有活动时窗、币种、门槛和剩余金额的权威值，翻译层只展示。

| 方案 | 适用条件与取舍 |
| --- | --- |
| Java 先验后换语言包 | 需要在线改文案。已有配置订阅就接在回调之后，不把配置平台的发布成功当作页面正确。[JDK 实测](../../labs/jdk-localized-template-reload/README.md) · [代码](../../labs/jdk-localized-template-reload/Verify.java) |
| [Nacos 订阅与整包校验](#nacos-listener) | 已有配置中心，需在线处置错文案。多一次发布版本协调，换取更新和修复都无需重启服务。 |
| [Nacos 订阅加本地快照](#nacos-restart) | 进程重启需保留最后生效的文案，且有可靠持久目录。增加本地写入、独占锁和首次部署管理。 |
| 随版本发布语言包 | 文案变更少。可把同一校验放进构建，坏包拒发；更容易审核，但不能即时改字。本仓库未验证实际部署流程。 |

请求读取已验快照 → 用业务传入的起止时间和 BigDecimal 门槛、剩余金额 → 显式语言渲染。坏配置保留旧版，不回退到带裸占位符的原文。合法重排在字段仍完整且格式正确时接受。[接单上限的分组监听](../../labs/nacos-order-config/README.md)和下方活动文案监听分别断言业务结果。

运行 `java -Dfile.encoding=UTF-8 labs/jdk-localized-template-reload/Verify.java`。2026-12-14 用 JDK 17.0.16、21.0.5 实测八类坏更新保留旧版、合法重排和 US 与 id-ID 格式差异。此命令仅验证本地渲染。

<a id="request-window"></a>

## 活动模板验过了，为什么有人的截止时间显示 null？

**先查实际请求的开始和结束文本。** 对必须展示完整时窗的活动，模板里的槽位齐全，仍可能收到空参数。页面组装时使用 [Templates.render](../../labs/jdk-localized-template-reload/Verify.java)，缺任何一端就返回空映射，调用方应同时清掉横幅和详情。补齐后按当前模板重试。只影响这次请求，无需重发配置。若业务允许长期有效，请另设已审核的无截止文案。

[复现与核对](../../labs/jdk-localized-template-reload/README.md#request-window)用 `java -Dfile.encoding=UTF-8 labs/jdk-localized-template-reload/Verify.java`。2026-12-23，macOS arm64，OpenJDK 17.0.16、21.0.5 均实测原顺序和重排后各 14 种缺失输入，检查 `notices=0 retry=0 recovered=2`。仅验 Java 返回值，未验页面清除或 Nacos 联调。

<a id="request-amount"></a>

## 剩余消费金额只有 0.004，活动提示却显示还差零

**先核对原始金额和精度约定。** 如果活动要求两位小数精确展示，门槛或剩余金额缺失、必须舍入时，这次请求应同时隐藏横幅和详情。入口是页面组装时的 [`Templates.render`](../../labs/jdk-localized-template-reload/Verify.java)。空映射要清掉两处旧内容。保留已生效的模板，重新取到有效金额就能展示。若所有请求都缺同一字段，再检查模板占位符。

从仓库根运行 `java -Dfile.encoding=UTF-8 labs/jdk-localized-template-reload/Verify.java`。检查两处 `guarded notices=0` 和下一次的 `minimum 12,34; sisa 0,01`。[JDK 17 与 21 的对照和证据](../../labs/jdk-localized-template-reload/README.md#request-amount)覆盖尾零、真零、门槛和剩余金额校验。无需引入配置中心。若业务合法使用更多小数位，先调整展示契约。是否达标由业务系统判定，本例未验证发奖。

已有 Nacos 时，沿用同一套渲染校验。2026-12-16 在 [Nacos 3.3.1 单节点](../../labs/nacos-order-config/README.md#request-amount)上验证了 v3 生效后，两次异常请求都没有提示，下一笔正常请求恢复两条文案，未重新发布。[监听与断言](../../labs/nacos-order-config/src/test/java/PromotionTemplateTest.java) · [运行脚本](../../labs/nacos-order-config/verify.sh)

<a id="nacos-listener"></a>

## Nacos 配置已更新，横幅和详情能否一起生效？

**已有 Nacos，且文案需要在线调整时**，建议把同一语言的两条提示和发布序号放在同一个配置项。每次先校验完整候选，再替换本地快照。若应用很少改文案，随包发版更容易审核，也不需要运行时协调版本。

- 以 public 命名空间、`PROMOTION_ID` 组和 `promotion-id-ID.properties` 为例。在 [Java 监听代码](../../labs/nacos-order-config/src/test/java/PromotionTemplateTest.java) 里，初值和回调都走 `Subscription.install`，请求通过 `render` 传入金额与时间。发布序号由业务方管理。
- 如果一条提示漏掉剩余金额，两条都保留上版。没有可用版本就暂停展示。修正后用更高序号发布。较小版本、同版不同内容、重复配置键均不能覆盖已生效版本。原版原文重投不再次切换。
- **只用内存比较时，防回退依赖当前对象保存的版本。** 重新发布 v1 后，两个已有监听器都保留 v3，没有版本历史的新对象却接受了 v1。跨重启要求防倒退时，还要约束发布端或持久化可信版本和正文。
- [最小配置、命令和证据](../../labs/nacos-order-config/README.md#promotion-listener) · [运行脚本](../../labs/nacos-order-config/verify.sh)。2026-12-14，macOS arm64、JDK 17.0.16、Nacos Server 和 Java SDK 3.3.1 三次实测。单节点、同一 JVM 内两个订阅回调和实际金额渲染均已核对。该对照组未重启进程。网络乱序、多实例同时切换及线上页面未验证。

<a id="nacos-restart"></a>

## Nacos 重发了旧活动文案，服务重启还能沿用修正版吗？

**能保留同一份可信本地文件时，先恢复上次正式提交的整份语言包，再订阅。** 如果只保留进程内版本，新进程可能接受服务端旧内容。若实例磁盘会被替换，本地快照不能独立提供跨实例保证。

1. 首次部署单独审核初始版本。此后启动在固定锁文件上取得写权限，用 [`Subscription.recover`](../../labs/nacos-order-config/src/test/java/PromotionTemplateTest.java) 复核已提交的来源、版本和两条模板。锁忙退出。缺失或损坏先暂停，不能拿当前远端内容自动重建。
2. [写入逻辑](../../labs/nacos-order-config/src/test/java/PromotionCheckpoint.java)先校验整包，再把带版本的正文写进同目录临时文件并原子替换，最后才切换内存。中断恢复只认正式文件。存储错误可能发生在替换之后，应停写、隐藏提示并重新打开正式文件核实。
3. [运行和证据](../../labs/nacos-order-config/README.md#promotion-restart) · [跨 JVM 中断测试](../../labs/nacos-order-config/src/test/java/PromotionRestartTest.java)。2026-12-14，macOS arm64、JDK 17.0.16、Nacos Server 与 Java SDK 3.3.1。配置中心重发 v1，替换前强停恢复 v3，替换后强停恢复 v4，随后接受合法 v6。另一个进程同时争锁被拒绝。
4. **完整旧备份仍会回退。** 实测把有效的 v3 备份放回 v4 的位置，进程会读到 v3。要防这种情况，需在备份之外另存可信的版本下限。未实测掉电恢复、共享文件系统或跨主机一致切换。

<a id="release-authority"></a>

## 恢复旧文案备份时，用独立版本记录挡住回退

要求冷启动不能展示旧版时，可以在独立 MySQL 中把作用域、生效版本、摘要与批准正文一笔提交。Java 启动只使用与主库批准记录匹配的本机副本，或直接读取批准正文。没有批准记录就不展示；不能因为本机文件语法正确或配置中心说「已发布」就显示旧版。

[实测和最小配置](../../labs/mysql-promotion-release-authority/README.md) · [发布与新 JVM 验证](../../labs/mysql-promotion-release-authority/ReleaseCheck.java)。`sh labs/mysql-promotion-release-authority/verify.sh` 实测完整 v3 旧文件、同版异文均不能覆盖 v4，两条文案均从 v4 渲染；坏 v5 与未审批分开处理。没有联调 Nacos 回调或多节点灾备。

<a id="nacos-mysql-authority"></a>

## Nacos 提前推了新版，MySQL 还没审批，冷启动会显示哪一版？

**显示 MySQL 已批准的完整语言包。** Nacos 提供传输内容；远端同一版本且正文摘要一致才能用，否则回到批准正文。无可信批准记录就隐藏两条，不靠候选或旧缓存。少改文案时也可直接从 MySQL 读；只靠本地备份不能防备份回退。

[接入和运行](../../labs/mysql-promotion-release-authority/README.md#nacos-mysql-authority) · [Java 渲染](../../labs/mysql-promotion-release-authority/NacosAuthority.java) · [联调断言](../../labs/mysql-promotion-release-authority/run.py) · [脚本](../../labs/nacos-startup-config-gate/verify.sh)。Nacos 3.3.1＋MySQL 8.0.46 实测，新 JVM 遇远端旧版、同版异文和未批新版都使用 v4；批准 v5 后远端回退也不降版。只验真实 HTTP 读取与合成审批，不是 Nacos SDK 回调或真实页面联调。

<a id="view-clear"></a>
## 活动提示清空后旧金额又出现，如何拦住迟到的回调？

**解决什么业务问题？** 新请求的剩余金额为 0.004，按两位小数规则必须隐藏。旧请求的 12.34 随后返回，可能导致活动横幅隐藏但详情残留，或两处旧值重新出现。

**建议怎么使用？** Swing 界面允许加载时短暂空白时，在发请求、换账号或离开页面时清空两处内容，结果返回时只接受当前请求的首次完成。同步组装只需处理[金额精度和空结果](#request-amount)。若旧版来自配置重发，应检查发布版本，不能靠页面请求顺序解决。

[模板输出](../../labs/jdk-localized-template-reload/Verify.java) → [控件接入与断言](../../labs/jdk-localized-template-reload/VerifyView.java) → [运行及证据](../../labs/jdk-localized-template-reload/README.md#view-clear)。2026-12-30，JDK 17 和 21 无窗口验证了 Swing 控件状态，未验浏览器或移动端。
