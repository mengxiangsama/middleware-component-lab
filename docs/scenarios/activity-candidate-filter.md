# 合成商城候选查空，为什么活动列表反而变多？

**解决什么问题？** 「浏览所有有效活动」和「只展示上游命中的活动」不是同一个请求。MyBatis-Plus 的条件式 `in` 在条件为 false 时不生成谓词：当上游明确找不到候选，空 ID 列表会意外退化为普通浏览。

**建议怎么使用？** 在服务入口拆成浏览和按候选查询两个方法。没有筛选请求才浏览；候选查询拿到有效的空集合就返回空结果，不进 Mapper；非空候选附加参数化 `IN`，同时保留上架、开始时间和截止时间条件。上游失败不是查空，应单独返回错误或按产品明确的降级处理。

| 方案 | 适用条件与取舍 |
| --- | --- |
| 服务入口分支＋MyBatis-Plus BaseMapper | 推荐。口径容易读懂，空集合不走数据库；[分页例程](#consistent-page)同步返回 0 条、总数 0。 |
| 在固定 SQL 分支写恒假条件 | Mapper 必须统一生成列表和计数时可用；要确保两者采用同一筛选、条件不来自客户端。设计替代，未在此例运行。 |
| 已有同库候选关系，用 `EXISTS` 查询 | 候选无需回应用或数量很大时可另评估；需定义关联键和索引。此例未实测。 |

[接入、运行和断言](../../labs/mybatis-plus-activity-candidates/README.md) · [真实 Wrapper 与 Mapper](../../labs/mybatis-plus-activity-candidates/Verify.java)。合成数据在 MyBatis-Plus 3.5.16＋MySQL 8.0.46 联调：旧空集合退化为 3 条，明确查空返回 0，指定有效候选只返回 1 条。与[发货导出的空授权与绑定错误](shipment-export-filter.md)不同，本例是活动业务候选，不提供真实权限实现。

<a id="consistent-page"></a>

## 合成活动总数是 2，第二页为什么空了？

**先确认分页插件生效，再决定总数和列表是否需要同一个读取时点。** 明确候选为空时直接返回总数 0、空列表。候选解析失败应返回错误。候选非空、每页 1 条、总数 2 却没有第 2 条时，检查计数之后是否有活动下架，以及两条 SQL 是否在同一事务中。

- 需要同一次响应的总数和本页相符时，在服务入口固定候选集合、毫秒时间与排序。用 [`Paging.restrictedPage`](../../labs/mybatis-plus-activity-candidates/Paging.java) 在新开的 MySQL InnoDB 可重复读短事务里执行 `selectPage`。同一连接上的两次普通查询共享快照，代价是可能仍看到刚下架的活动。活动参与或领取时必须重新核对有效性。
- 若业务要求尽量展示最新状态，可以接受计数后列表缩短，就允许独立读取并提示刷新。按页仅取列表、不需要精确总数时也可考虑省略计数，后一种本例未测。跨请求翻页要固定同一版数据需另做快照。
- 同一 [`active(now)`](../../labs/mybatis-plus-activity-candidates/Verify.java) 同时约束上架和时间窗口，按唯一 ID 排序。`overflow=false` 使越界请求保留当前总数并返回空页，不跳回首页。重复候选 ID 也只出现一次。

从仓库根执行 `sh labs/mybatis-plus-activity-candidates/verify.sh --pages`。见[启动脚本](../../labs/mybatis-plus-activity-candidates/verify.sh)和[依赖、SQL 次数与核对结果](../../labs/mybatis-plus-activity-candidates/README.md#consistent-page)。2026-12-15，MyBatis-Plus 3.5.16、MySQL 8.0.46 实测。两条命中活动中，计数后下架 102，读已提交事务和可重复读自动提交均得到总数 2、第二页空。可重复读短事务得到总数 2、第二页 `[102]`。新请求均为总数 1、第二页空。未接真实活动接口或验证跨页快照。
