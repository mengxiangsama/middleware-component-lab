# 箱子看板有实付却显示 0 次访问，怎么判断是真零还是没采到？

**解决什么问题？** 页面级访问与箱子级订单没有同一个维度。把订单行里的访问填 0，再按箱子过滤，会把不知道的值当成 0。

**建议怎么使用？** 先核对两端是否真的有同一业务箱子键和同一渠道。没有就拆成页面访问和箱子实付两张图，不展示箱子转化。有可信映射和采集完整性证明后，再用 ClickHouse 统一到「日、箱子」粒度，输出真实 0 或明确的未知。

| 方案 | 适用条件与取舍 | 验证 |
| --- | --- | --- |
| 页面访问和箱子实付分开 | 详情事件缺箱子键，或订单渠道尚无法确认；保留可解释的现有指标，不能提供箱子访客数 | [错把未知当 0 的 SQL 对照](../../labs/clickhouse-box-visit-sales/README.md)；[页面次数/登录人数口径](visit-pv-uv.md)是独立方案 |
| ClickHouse 按箱子并列展示 | 两端映射和时间、渠道口径都已确认；访问来源有独立的覆盖状态，订单数据另验完整性 | [ClickHouse 22.8.5.29 实测](../../labs/clickhouse-box-visit-sales/README.md)：B 20 元但访问未知，C 7 元且确实 0 次；A 跨到未完整的一天时区间仍未知 |
| 访问归因到订单后算转化 | 需要可核验的用户或会话关联、归因窗口和去重策略 | 仅后续设计，不是并列总量相除；未验证 |

业务接入顺序：看板筛选 → 确认两端的稳定箱子键及渠道 → ClickHouse 各自聚合后连接 → 看板区分 0 和 NULL。优先核对一条已知箱子的真实详情事件，再以选 / 不选箱子对照图表实际 SQL；如果只有页面级数据，把箱子选择器限定在实付图即可。实付的落日时点用业务确认的付费时间，不想当然用订单创建。未知的箱子访问不计入某箱子，也不能静默从“完整”校验移除。

```sh
sh labs/clickhouse-box-visit-sales/verify.sh
```

[参数化 SQL](../../labs/clickhouse-box-visit-sales/daily.sql) · [合成夹具与验证边界](../../labs/clickhouse-box-visit-sales/README.md)。2026-12-10 托管云实测，未涉及真实 Quick BI、渠道埋点、产品词典或支付转化。

## 箱子换分类后，历史金额该算到哪里？

这与上文的“箱子是否采到访问”是两个问题。若报表要看**下单时分类**，用订单快照，或先按商品作用域和下单时刻匹配完整历史，再按选出的分类汇总。当前目录 `FINAL` 是另一个有效口径，不能从它反推历史；先筛分类再找旧版本会复活已经失效的类别。

[ClickHouse 22.8.5.29 分类例程](../../labs/clickhouse-box-category-as-of/README.md) · [区间匹配 SQL](../../labs/clickhouse-box-category-as-of/classify.sql)。五单合计 ¥21，当前目录分类 2 合计 ¥6，下单时已知分类 2 为 ¥9，提前过滤历史的错误对照为 ¥14；缺历史 ¥3 待归类。增加缺口、重叠仍一单一行。命令 `sh labs/clickhouse-box-category-as-of/verify.sh`。保留下单时刻口径，未验证真实 BI 或访问归因。

## 同名功能两行，点箱子详情却查到另一行？

先对比库中精确编号、原始 JSON token、前端传参和后端绑定，排除长编号舍入。两行同名可以挨在一起，仍用各自的字符串编号作为键和标签之外的筛选条件。保留访问量和金额的数值型，别把所有字段都转成文本。

[MySQL＋JDBC＋Jackson＋Node 点击联调](../../labs/mysql-jackson-box-drilldown/README.md) · [精确参数绑定](../../labs/mysql-jackson-box-drilldown/Verify.java)。数字 JSON 两次都查出 110 分，字符串 JSON 分别查出 110/220 分。命令 `sh labs/mysql-jackson-box-drilldown/verify.sh`。是 JSON 与 SQL 往返，不是 Quick BI 联调，也不改变访问采集和分类口径。
