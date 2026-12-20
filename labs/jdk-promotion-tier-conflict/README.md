# JDK BigDecimal：同一满减活动不能重复定义同一金额门槛

**解决什么问题？** 运营把同一个活动的「满 100 减 12」和「满 100.00 减 18」一起发布。Java 用原始金额做 HashSet 判重会放行两行；之后按金额建 TreeMap 却只剩一条，导致 ¥100 的订单随导入顺序变成 ¥82 或 ¥88。预期是这次发布被拒绝，旧版仍按满 100 减 10 报 ¥90。

**怎么使用？** 在规则加载后、报价使用前，将同一活动版本的候选规则全部验完。把文本金额用 BigDecimal 解析，按人民币精确到分（允许尾零，不四舍五入），以规范化后的金额作为门槛键。一个门槛只能有一行，即使两行折扣相同也拒绝；更正后整版替换。报价取得一次不可变快照，按“不叠加、只取不高于合资格金额的最高门槛”匹配。

## 接入步骤

1. **依赖：** JDK 21，无 Maven 依赖。若来源是 MySQL，金额列用匹配合同精度的 DECIMAL，通过 JDBC `getBigDecimal` 取得；如需拒绝原始输入多余的非零小数位，先校验再写库，不靠读库查回已舍入的数字。
2. **发布：** 将同一活动的版本和完整规则交给 [示例 Promotion.publish](Verify.java)。应用先把候选建成按数值排序的表，校验唯一、正数及减额不大于门槛，最后一次替换；任何校验出错都不动旧版。空列表不是关闭活动指令，停用应另有明确状态。不同活动各用自己的规则表。
3. **报价：** 从服务端取得合资格金额，调用 `quote`，记录所用活动版本、减额和应付。¥199.99 仍在 ¥100 档，¥200.00 才进入第二档。这里不计算限品券的适用额；若允许多档累减或选最大优惠，不能照搬 `floorEntry`。
4. **多实例：** 示例只更新当前进程，用于本地验收和说明算法。真正下单前应校验同一持久化已发布版本并复算；[同库版本与下单](../../docs/scenarios/coupon-scoped-threshold.md)另有实测。

## 运行并核对

从仓库根运行：

```bash
java labs/jdk-promotion-tier-conflict/Verify.java
java -ea labs/jdk-promotion-tier-conflict/Verify.java
```

2026-12-20 在 Linux x86_64 / OpenJDK 21.0.13.1 运行，两条命令均通过。原始键去重剩 2，输入翻转导致旧做法应付 ¥82 / ¥88；规范化后两种顺序、同价同减重复、非零分厘均拒绝，先加载的 ¥80 档也不泄漏。修正后版本 2 在 ¥99.99 / ¥100 / ¥199.99 / ¥200 的应付为 ¥99.99 / ¥85 / ¥184.99 / ¥170。验证限于本机规则发布与报价，无数据库联调、券核销、多实例传播或生产交易。

依据：[JDK 21 BigDecimal 的 compareTo、equals、setScale](https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/math/BigDecimal.html) · [OpenJDK 21 BigDecimal 源码](https://github.com/openjdk/jdk21u/blob/master/src/java.base/share/classes/java/math/BigDecimal.java)。
