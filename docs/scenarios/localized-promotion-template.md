# 活动提示热更新：模板有错时保留上版

**解决什么问题？** 活动页面新文案能加载，但印尼语消费门槛提示把花括号直接展示给用户、漏掉剩余金额，或按服务端默认格式显示小数。

**建议怎么用？** 热更新先按明确的参数契约校验整份语言包，再一次切换；用请求语言格式化金额。业务服务保有活动时窗、币种、门槛和剩余金额的权威值，翻译层只展示。

| 方案 | 适用条件与取舍 |
| --- | --- |
| Java 先验后换语言包 | 需要在线改文案。已有配置订阅就接在回调之后，不把配置平台的发布成功当作页面正确。[JDK 实测](../../labs/jdk-localized-template-reload/README.md) · [代码](../../labs/jdk-localized-template-reload/Verify.java) |
| [Nacos 订阅与整包校验](#nacos-listener) | 已有配置中心，需在线处置错文案。多一次发布版本协调，换取更新和修复都无需重启服务。 |
| 随版本发布语言包 | 文案变更少。可把同一校验放进构建，坏包拒发；更容易审核，但不能即时改字。本仓库未验证实际部署流程。 |

请求读取已验快照 → 用业务传入的起止时间和 BigDecimal 门槛、剩余金额 → 显式语言渲染。坏配置保留旧版，不回退到带裸占位符的原文。合法重排在字段仍完整且格式正确时接受。[接单上限的分组监听](../../labs/nacos-order-config/README.md)和下方活动文案监听分别断言业务结果。

运行 `java -Dfile.encoding=UTF-8 labs/jdk-localized-template-reload/Verify.java`。2026-12-14 用 JDK 17.0.16、21.0.5 实测八类坏更新保留旧版、合法重排和 US 与 id-ID 格式差异。此命令仅验证本地渲染。

<a id="nacos-listener"></a>

## Nacos 配置已更新，横幅和详情能否一起生效？

**已有 Nacos，且文案需要在线调整时**，建议把同一语言的两条提示和发布序号放在同一个配置项。每次先校验完整候选，再替换本地快照。若应用很少改文案，随包发版更容易审核，也不需要运行时协调版本。

- 以 public 命名空间、`PROMOTION_ID` 组和 `promotion-id-ID.properties` 为例。在 [Java 监听代码](../../labs/nacos-order-config/src/test/java/PromotionTemplateTest.java) 里，初值和回调都走 `Subscription.install`，请求通过 `render` 传入金额与时间。发布序号由业务方管理。
- 如果一条提示漏掉剩余金额，两条都保留上版。没有可用版本就暂停展示。修正后用更高序号发布。较小版本、同版不同内容、重复配置键均不能覆盖已生效版本。原版原文重投不再次切换。
- **防回退只在当前对象保存了版本时有效。** 重新发布 v1 后，两个已有监听器都保留 v3，没有版本历史的新对象却接受了 v1。跨重启要求防倒退时，还要约束发布端或持久化可信版本和正文。
- [最小配置、命令和证据](../../labs/nacos-order-config/README.md#promotion-listener) · [运行脚本](../../labs/nacos-order-config/verify.sh)。2026-12-14，macOS arm64、JDK 17.0.16、Nacos Server 和 Java SDK 3.3.1 三次实测。单节点、同一 JVM 内两个订阅回调和实际金额渲染均已核对。未实测进程重启、网络乱序、多实例同时切换或线上活动页面。
