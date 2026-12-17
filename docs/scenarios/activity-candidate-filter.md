# 合成商城候选查空，为什么活动列表反而变多？

**解决什么问题？** 「浏览所有有效活动」和「只展示上游命中的活动」不是同一个请求。MyBatis-Plus 的条件式 `in` 在条件为 false 时不生成谓词：当上游明确找不到候选，空 ID 列表会意外退化为普通浏览。

**建议怎么使用？** 在服务入口拆成浏览和按候选查询两个方法。没有筛选请求才浏览；候选查询拿到有效的空集合就返回空结果，不进 Mapper；非空候选附加参数化 `IN`，同时保留上架、开始时间和截止时间条件。上游失败不是查空，应单独返回错误或按产品明确的降级处理。

| 方案 | 适用条件与取舍 |
| --- | --- |
| 服务入口分支＋MyBatis-Plus BaseMapper | 推荐。口径容易读懂，空集合不走数据库；[分页例程](#consistent-page)同步返回 0 条、总数 0。 |
| 首屏保存有序 ID，后续按版读取 | [跨请求固定清单](#activity-snapshot)适合小候选集，需承担存储与清理成本。 |
| 首屏请求键和回执 | [同号找回第一份已提交快照](#activity-first-page-receipt)，适合创建响应可能丢失的场景。同键写入需等锁，还要保留回执。 |
| 在固定 SQL 分支写恒假条件 | Mapper 必须统一生成列表和计数时可用；要确保两者采用同一筛选、条件不来自客户端。设计替代，未在此例运行。 |
| 已有同库候选关系，用 `EXISTS` 查询 | 候选无需回应用或数量很大时可另评估；需定义关联键和索引。此例未实测。 |

[接入、运行和断言](../../labs/mybatis-plus-activity-candidates/README.md) · [真实 Wrapper 与 Mapper](../../labs/mybatis-plus-activity-candidates/Verify.java)。合成数据在 MyBatis-Plus 3.5.16＋MySQL 8.0.46 联调：旧空集合退化为 3 条，明确查空返回 0，指定有效候选只返回 1 条。与[发货导出的空授权与绑定错误](shipment-export-filter.md)不同，本例是活动业务候选，不提供真实权限实现。

<a id="consistent-page"></a>

## 合成活动总数是 2，第二页为什么空了？

**先确认分页插件生效，再决定总数和列表是否需要同一个读取时点。** 明确候选为空时直接返回总数 0、空列表。候选解析失败应返回错误。候选非空、每页 1 条、总数 2 却没有第 2 条时，检查计数之后是否有活动下架，以及两条 SQL 是否在同一事务中。

- 需要同一次响应的总数和本页相符时，在服务入口固定候选集合、毫秒时间与排序。用 [`Paging.restrictedPage`](../../labs/mybatis-plus-activity-candidates/Paging.java) 在新开的 MySQL InnoDB 可重复读短事务里执行 `selectPage`。同一连接上的两次普通查询共享快照，代价是可能仍看到刚下架的活动。活动参与或领取时必须重新核对有效性。
- 若业务要求尽量展示最新状态，可以接受计数后列表缩短，就允许独立读取并提示刷新。按页仅取列表、不需要精确总数时也可考虑省略计数，后一种本例未测。跨请求翻页需固定同一版时，见[有期限的活动清单](#activity-snapshot)。
- 同一 [`active(now)`](../../labs/mybatis-plus-activity-candidates/Verify.java) 同时约束上架和时间窗口，按唯一 ID 排序。`overflow=false` 使越界请求保留当前总数并返回空页，不跳回首页。重复候选 ID 也只出现一次。

从仓库根执行 `sh labs/mybatis-plus-activity-candidates/verify.sh --pages`。见[启动脚本](../../labs/mybatis-plus-activity-candidates/verify.sh)和[依赖、SQL 次数与核对结果](../../labs/mybatis-plus-activity-candidates/README.md#consistent-page)。2026-12-15，MyBatis-Plus 3.5.16、MySQL 8.0.46 实测。两条命中活动中，计数后下架 102，读已提交事务和可重复读自动提交均得到总数 2、第二页空。可重复读短事务得到总数 2、第二页 `[102]`。新请求均为总数 1、第二页空。本组未接真实活动接口，验证范围仅限一次响应。

<a id="activity-snapshot"></a>

## 上游一直换候选，怎样让合成活动三次翻页不重不漏？

**解决什么业务问题？** 第一页看到 101，第二次请求前 102 被下架，第三次请求前推荐又变了。即使每次的总数和列表一致，逐次重查也可能跳过原来应该看到的活动。

**建议怎么使用？** 产品允许短时查看旧结果且需要连续翻页时，首次保存命中的有序活动 ID 和总数，后续只读指定版本。这里每次最多输入 200 个 ID，五分钟有效。只需单次计数和本页一致就用[短事务](#consistent-page)，可免去快照写入和清理成本。下架内容必须立即隐藏时选择实时查询或让旧版失效。

1. 在活动查询服务鉴权后，按查看人、规范化筛选和页大小建立上下文。由 [MyBatis-Plus](../../labs/mybatis-plus-activity-candidates/Verify.java) 按首次候选、上架状态与起止毫秒查询，用唯一 ID 排序。[Snapshot.create](../../labs/mybatis-plus-activity-candidates/Snapshot.java) 在同一连接将[版本及明细](../../labs/mybatis-plus-activity-candidates/snapshot.sql)写入 MySQL，提交后才返回版本和第一页。
2. 后续请求带原版本及页号，`Snapshot.read` 用一次短事务读头和明细。读失败可重试同版本。版本过期、换用户或改筛选时拒绝续读，提示从头刷新。不要跨 HTTP 请求持有事务。旧页仅冻结 ID 和顺序，活动详情、资格、名额须另外核对。
3. 主动刷新创建新版本。首次 POST 丢回包且未取得版本号时，仅发普通 POST 无法保证拿到首版；需要重试取回首版时用[首次创建回执](#activity-first-page-receipt)。写入失败回滚，清理时调用 `purge` 分批删头并级联删行。明细不全返回错误，不能用实时结果补入旧页。

在仓库根执行 `sh labs/mybatis-plus-activity-candidates/verify.sh --snapshot`。见[运行脚本](../../labs/mybatis-plus-activity-candidates/verify.sh)、[隔离数据](../../labs/mybatis-plus-activity-candidates/run.py)、[回环 HTTP 与双连接断言](../../labs/mybatis-plus-activity-candidates/SnapshotHttp.java)和[依赖、命令、输出与官方资料](../../labs/mybatis-plus-activity-candidates/README.md#activity-snapshot)。2026-12-15 在 macOS arm64、JDK 21.0.5、MyBatis-Plus 3.5.16、MySQL 8.0.46 上实测。原版三页各一条，依次为 101、102、106，刷新只有 104。两次并发刷新版本分离，截止前读头的事务在清理后仍读到 106，截止时新请求返回 404。使用合成候选与时钟，未验证实际鉴权、真实活动接口、跨机时钟或主从延迟。

<a id="activity-first-page-receipt"></a>

## 首屏没有拿到版本号，重发 POST 一定能取回原版吗？

**解决什么业务问题？** 合成活动首屏已选出 101、102、106，回包却丢了。重试时推荐只剩 104，用户希望恢复上一次结果。先区分“已创建但未收到”和“第一笔没有提交”。

**建议怎么使用？** 只发普通 POST 无法保证取回原版。需要保留本次结果时，在发请求前固定 `Idempotency-Key`，按查看者和键保存首屏回执。在[支持按版翻页的 Java 示例](#activity-snapshot)里，已拿到 UUID 就用原 UUID 读后续页。这里的 Python 回执示例仅实现首屏创建与重放。只要求单个响应的总数与本页一致时用[短事务](#consistent-page)，省掉快照与回执写入。

1. 在活动查询入口完成鉴权和参数规范化，向 `POST /activity-snapshots` 提交类别和页大小。通过 [MySQL 表](../../labs/mysql-activity-snapshot-receipt/schema.sql)的查看者、请求键联合主键串行处理。[first_page](../../labs/mysql-activity-snapshot-receipt/verify_receipt.py) 在同一事务保存有序活动 ID 和回执。第一次成功创建返回 201。重试要保持查看者、键和查询一致，改查询返回 409。
2. 原请求已提交且快照仍有效，排队重试返回 200、同版本、首页 101、总数 3。空名单也可重放。首笔回滚，排队请求可以按当时的候选首次创建，得到 104。MySQL 1205 锁等待超时显式整笔回滚，返回 503，限次退避后沿用原键。
3. 先锁回执，再锁快照，再单独读取数据库当前时间。排队期间到期或快照已清理、回执仍在时返回 410，提示主动刷新换新键。不能只按入口时间判断。回执保留应覆盖重试期，旧键清退后如何拒绝迟到重试仍待验证。

在仓库根执行 `sh labs/mysql-activity-snapshot-receipt/verify.sh`。见[接入、依赖、关键输出与官方资料](../../labs/mysql-activity-snapshot-receipt/README.md#receipt-waits)、[启动脚本](../../labs/mysql-activity-snapshot-receipt/verify.sh)、[真实锁等待和并发 HTTP 断言](../../labs/mysql-activity-snapshot-receipt/verify_waits.py)与[回执核对 SQL](../../labs/mysql-activity-snapshot-receipt/check.sql)。

2026-12-17 在 macOS arm64、CPython 3.13.7、MySQL 8.0.46、PyMySQL 1.1.2 实测。五组同键竞争各新增一份快照和一条回执。跨期对照中，按到达时间判断会返回 200，等回执或快照锁后复核均为 410。另回归 MyBatis-Plus 3.5.16 的普通创建与按版翻页，两例使用不同表和版本格式，未做跨实现续读。合成候选与身份，未验真实活动接口、权限变更或主从切换。参与和领奖时另验资格。
