# 箱子看板有实付却显示 0 次访问，怎么判断是真零还是没采到？

**解决什么问题？** 页面级访问与箱子级订单没有同一个维度。把订单行里的访问填 0，再按箱子过滤，会把不知道的值当成 0。

**建议怎么使用？** 先核对两端是否真的有同一业务箱子键和同一渠道。没有就拆成页面访问和箱子实付两张图，不展示箱子转化。有可信映射和采集完整性证明后，再用 ClickHouse 统一到「日、箱子」粒度，输出真实 0 或明确的未知。

| 方案 | 适用条件与取舍 | 验证 |
| --- | --- | --- |
| 页面访问和箱子实付分开 | 详情事件缺箱子键，或订单渠道尚无法确认；保留可解释的现有指标，不能提供箱子访客数 | [错把未知当 0 的 SQL 对照](../../labs/clickhouse-box-visit-sales/README.md)；[页面次数/登录人数口径](visit-pv-uv.md)是独立方案 |
| ClickHouse 按箱子并列展示 | 两端映射和时间、渠道口径都已确认；访问来源有独立的覆盖状态，订单数据另验完整性 | [ClickHouse 22.8.5.29 实测](../../labs/clickhouse-box-visit-sales/README.md)：B 20 元但访问未知，C 7 元且确实 0 次；A 跨到未完整的一天时区间仍未知 |
| 已付款订单按最近详情归因 | 两端可核实身份、箱子与归因窗口；仅分配已付款金额，不是转化率 | [最近详情归因](#paid-view-attribution)，ClickHouse 22.8.5.29 合成数据实测 |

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

<a id="paid-view-attribution"></a>

## 已付款订单想查来自哪次详情访问

有可靠店铺、箱子、登录用户 ID 和真实付费时间时，可约定以付款前 30 分钟内最后一条合格详情作为归因。ClickHouse 先合并同人同箱同毫秒的候选，再以 ASOF LEFT JOIN 保留一单一行。同入口重复不会多算钱；付款和访问同毫秒、同时多入口或身份缺失时保留未知。午夜看板取北京时间付款日，前一天最后半小时的访问仍可匹配。不能用归因金额掩盖未采到的访问，也不能把两组总量直接相除当因果转化。

[运行命令和证据](../../labs/clickhouse-box-visit-attribution/README.md) · [关联 SQL](../../labs/clickhouse-box-visit-attribution/attribution.sql) · [实测断言](../../labs/clickhouse-box-visit-attribution/verify_attribution.py)。2026-12-16 真实 ClickHouse 22.8.5.29：8 单 ¥36 中 3 单 ¥16 可归因，普通关联会把一笔 ¥1 算成 ¥3；迟到访问只改归因入口、同入口重投不改结果。无可信身份或采集证明时，沿用分开看板，未验证真实转化率、退款和发布版本。

<a id="closed-attribution-report"></a>

## 付费日已结算，缺前一天最后半小时的访问能发归因报表吗？

**先别发历史定稿。** 30 分钟归因跨日时，需要核对当日付款、当日详情和前一天最后半小时详情的独立冻结清单。清单没到不等于没访问，同样行数也不保证内容一致。等范围齐了再封版；补报另发新报告，原版仍可对账。不具备独立清单时只做[实时诊断](#paid-view-attribution)或分开展示。

[接入与命令](../../labs/clickhouse-box-visit-attribution/README.md#closed-attribution-report) · [封版及归档](../../labs/clickhouse-box-visit-attribution/closed_report.py) · [实测](../../labs/clickhouse-box-visit-attribution/verify_closed_report.py)。ClickHouse 22.8.5.29 验证缺尾段和等量错人拒发；迟到仅改入口，两版都为 2 单/300 分。合成冻结输入、单写者，未验实际采集、退款或 BI。

<a id="checked-attribution"></a>

## 日结清单核过了，订单金额没变，为什么归因入口从搜索变成首页？

**解决什么业务问题？** 核对完成时，订单 101 在付款前只看过搜索入口的箱子详情。归因查询开始前，同一批次补进一条更近的首页访问。如果重读原表，订单仍是一笔 320 分，入口却变成首页。只对订单号和金额无法发现这次变化。

**建议怎么使用？** 先问来源版本是否还能补写。能保证冻结后只读，沿用[按版本重读](#closed-attribution-report)。若批次较小、能取得独立可信的清单，但物理表还可能变动，用[已核对的付款和访问行](../../labs/clickhouse-box-visit-attribution/closed_report.py)作为本次 ClickHouse 归因查询的外部表。多一次传输，换来报告只计算清单里的数据。若缺前日尾段的清单，两种方式都不能封版。

1. 单个发布者在归因日结处调用 `archive(..., checked=True)`。保留原有三段核对和[最近一次有效访问规则](../../labs/clickhouse-box-visit-attribution/attribution.sql)。新方式要求客户端支持查询外部表。
2. 回放沿用原报告号、计算方式和清单。旧方式的存档不自动变为已核对行的结果。补报时换来源版本、更新清单、另发报告号。旧号与新依据冲突时停止。
3. [本机运行与输出](../../labs/clickhouse-box-visit-attribution/README.md#checked-attribution) · [客户端与入口](../../labs/clickhouse-box-visit-attribution/verify_container.py) · [在核对和计算之间插入新行的测试](../../labs/clickhouse-box-visit-attribution/verify_checked.py)。2026-12-20 在 ClickHouse 22.8.21.38 单节点实测，直接使用已核对行的原报告保留搜索，收到新清单后另发的补报归到首页。未测真实采集、并发发布、退款或 BI。
