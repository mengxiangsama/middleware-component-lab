# 卡片涨跌排行榜：同评级比较，按最新成交价分档

**解决什么业务问题？** 同一卡片不同评级的成交不能当成一条价格线。上一期最后成交为 PSA 10 的 ¥900，本期最后一笔却是 PSA 9 的 ¥500；直接比较会显示跌 44.44%，即使两档实际上都涨了。

**怎么使用？** 报表先固定市场、币种与评级身份。对每个等级取本区间最后成交、区间前最后成交，按两笔算变化；再按最新成交价归入不重叠的价格档。没有同评级前价，显示“无可比前价”，不填 0%。

| 方案 | 适用条件及取舍 | 证据 |
| --- | --- | --- |
| 只有卖家标题和可信卡片标签，尚未确定目录 ID | [先核对同身份的全部 ID](#catalog-identity)，避免因低分异名被过滤而误挂价格 | Go 回环与 RapidFuzz 验至内存明细 |
| MySQL 同评级窗口排行（推荐） | 已有标准评级、稳定成交键；按最新价筛选展示。只比较已完成且有效正价，评级未知不进同评级榜。 | [实测步骤与断言](../../labs/mysql-card-grade-return/README.md)，MySQL 8.0.46。 |
| Go 拉取、PyMySQL 逐页登记、MySQL 排行 | 行情页可能重叠，有可靠的事件身份和评级映射。多维护一行来源进度及逐事件回执，支持同页重试和冲突回滚 | [真实回环 HTTP 与 MySQL 联调](#page-replay)，未接真实市场 |
| 先按成交行分档再聚合 | 业务要价档内成交量、均价，不要求以当前价格筛卡或按同评级算回报。 | 这是另一口径，本场景未实测。 |
| 保存带版本的同评级快照 | 实际历史量很大，需要减少重复扫描，并且能定义补录、修订和发布规则。 | 候选，未实测。 |

入口将日期换为 UTC 时间边界并绑定参数。SQL 先配对，后分档：¥499.99 仍可作为最新 ¥500 的前价；¥500 只进中档，¥1000 只进高档。跨市场、跨币种或价格口径变化时，要先定义可比条件，不能只按成交时间拼接。显示评级由同一序列的最新成交和可信元数据确定，不用任意一条历史记录的标签。

[卡价小数精度](card-price-precision.md)处理数值存储与回填，[日末估值](card-price-as-of-day.md)处理无当日报价时是否沿用。本页只处理成交之间的对比。若目录自己的卡片 ID 已经唯一绑定所有评级和变体，应先核实这一不变量，而不是盲目改身份键。

<a id="catalog-identity"></a>

## 标题只有一张卡过线，成交价就能挂到它名下吗？

**解决什么业务问题？** 卖家标题匹配出一张满分图像版 PSA 10。完整目录里另一内部 ID 的年季、系列、球员、文本编号、变体及评级都一样，异名标题只得 8.511 分。只查过线结果会误把前者当成唯一，影响后续同评级涨跌。

**建议怎么使用？** 若渠道约定标题末尾必须是卡号，先[核对原文尾号](#title-number)。如果来源已有可信且唯一的卡片映射，直接核对映射。需要标题辅助时，在[成交状态和时间核验](#intake-contract)之后、生成行情入库明细之前调用 [RapidFuzz 目录校验](../../labs/rapidfuzz-card-catalog-gate/verify.py)。用同一完整版本检查结构化身份是否唯一，并要求该 ID 自己通过标题检查。变体或评级缺失、同身份两号、只有其他评级过线都不能自动挂价。仅有照片无法鉴真或自动评级。

- 整页交付时按同一来源的原文事件号关联可信标签。挂牌跳过，任一成交待核对就暂缓整页。核准目录后传入新快照重试。旧快照仍然保留歧义。重复写库另查[成交回执](#page-replay)。
- [依赖、接入和证据](../../labs/rapidfuzz-card-catalog-gate/README.md#catalog-identity) · [低分冲突与借分断言](../../labs/rapidfuzz-card-catalog-gate/verify_identity.py) · [真实回环行情页](../../labs/rapidfuzz-card-catalog-gate/verify_page.py) · [运行脚本](../../labs/rapidfuzz-card-catalog-gate/verify.sh)。仓库根运行 `sh labs/rapidfuzz-card-catalog-gate/verify.sh --page`。
- 2026-12-21，macOS arm64、Go 1.24.2、CPython 3.13.7、RapidFuzz 3.14.7。480 组别名和排列均保留歧义。Go 经回环 HTTP 拉取两笔成交和一笔挂牌，Python 遇一笔冲突时交付 0 笔，更正目录后重拉得到相同两笔。实测到内存明细，未接真实市场或 MySQL。

<a id="tag-conflict"></a>

## 同一笔成交既标裸卡又标 PSA10，哪条能进榜？

**先暂停整页挂价。** 若来源在同一版本为成交号 `7` 交了两套评级，先转字典会让最后一行决定 9.8765 归哪张卡，两种身份都可能通过标题检查。要求同来源、同页同版的标签原行，在[目录匹配](#catalog-identity)前逐笔核对。完全相同的标签重投可折叠，冲突退回核实。跨页事件的重投另看[数据库回执](#page-replay)。

[接入和输出](../../labs/rapidfuzz-card-catalog-gate/README.md#tag-conflict) · [标签核对](../../labs/rapidfuzz-card-catalog-gate/verify_page.py) · [回环示例](../../labs/rapidfuzz-card-catalog-gate/verify_tags.py)。2026-12-23，macOS arm64，Go 1.24.2、Python 3.13.7、RapidFuzz 3.14.7。运行 `sh labs/rapidfuzz-card-catalog-gate/verify.sh --page`，冲突两种顺序均为 `facts=0`，纠正后两笔归属稳定。未联调生产源或写库。

<a id="intake-contract"></a>

## 卡价 JSON 是挂牌还是成交？先过入榜门禁

Go 拉取端在模型前核对 HTTP、完整 JSON、字符串金额、空币种值和时间契约。价格保留四位，美元缺值不变零；未知状态、挂牌、无可靠成交时间不能进入同评级涨跌。只收到 JSON 不等于已有可比成交；上游已提供标准事实时可直接使用本页 MySQL 方案，不必另上 Go。

[回环 HTTP／Go 实测](../../labs/go-card-feed-intake/README.md) · [校验](../../labs/go-card-feed-intake/feed.go) · [样本测试](../../labs/go-card-feed-intake/feed_test.go)。合成的四行中只有一条符合成交条件。未接真实市场，未核实真实状态或时区。合成数据写库另见[多页联调](#page-replay)。

<a id="duplicate-fields"></a>
### 同一行有两个价格或状态，怎么防止挂牌进入成交榜？

在拉取端收到原始 JSON 后、写入成交表前校验。用 `Fetch` 检查 HTTP 和响应大小，再由 `Decode` 逐个读键。同一对象里的已知字段只能出现一次。单个 `status` 可以使用，先有 `Status` 再有 `status` 时整页拒绝。只检查入参约定的字段，保留无关扩展。若中间层已经覆盖了第一份值，需要回到原始响应核查。

顶层 `Items` 重复也不能当作正常空页。报错时不要发布前几条或推进采集进度。待来源更正后重读，写入幂等仍需按稳定成交键处理。若数据已落库，需另外核对受影响的记录和榜单版本。只调整 MySQL 分档或提高小数精度都不能找回被覆盖的值。

在 `labs/go-card-feed-intake` 运行 `GOTOOLCHAIN=local GOPROXY=off go test -v -count=1 ./...`。2026-12-14 用 Go 1.24.2 在 macOS arm64 通过[12 组冲突页和更正重读验证](../../labs/go-card-feed-intake/README.md#duplicate-fields)。冲突页零输出，更正后成交 1.2345、挂牌 500.00，重复读取结果一致。当天仅验证回环输入，未联调榜单发布或数据库。

<a id="page-replay"></a>

## 行情翻页重复成交，页尾又改价，涨跌榜怎么避免半页入账？

**先问来源编号代表什么。** 若它在同一来源内永久标识一条不可变事件，且分页顺序稳定，建议将事件回执、成交和采集进度放在同一个 InnoDB 事务。若挂牌转成交仍复用原号、允许历史改价或翻页时数据会漂移，先确认版本、撤销和分页快照契约。本例遇到冲突会停页，不能自动判定该采用哪个版本。

| 入口 | 负责什么 | 代价与适用条件 |
| --- | --- | --- |
| [Go 拉取与分类](../../labs/go-card-feed-intake/cmd/grade-page/main.go) | 在开事务前读取整页。校验状态、金额和时刻，传递原始字符串编号和万分单位 | 已有可信标准成交表时，可直接运行上方 MySQL 窗口排行 |
| [PyMySQL 写入](../../labs/mysql-card-grade-return/feed_import.py) | 用可信映射关联卡片、评级与成交号。先按来源和事件号核对历史，再排除挂牌。同号同事实跳过新增，同号异价、异时或成交变挂牌整页回滚 | 每个来源串行推进一行进度，牺牲同源并发写入吞吐，换取可核查的重试边界 |
| [同评级排行](../../labs/mysql-card-grade-return/ranking.sql) | 对已提交成交先配对，再用最新价分档 | 每页单独提交。若要求所有页收齐才可见，仍需独立批次和发布规则 |

数据库超时或断线后先读已提交进度。未提交则重新抓取原页，已提交的末页可重交相同内容核验。遇到主键冲突先查来源映射，不能把所有 1062 都当作重复成功。若回执与实际成交不符，暂停并核对可信来源，不能用重试覆盖原账。

从仓库根运行 `sh labs/mysql-card-grade-return/verify.sh --feed`。2026-12-15 在 macOS arm64、Go 1.24.2、CPython 3.13.7、PyMySQL 1.1.2、MySQL 8.0.46 上联调。两个连接交同一页，只应用一次。5 个事件中 4 笔成交，PSA 9 的 499.9999 前价保留，最新 500 仅进中档。见[最小配置和证据](../../labs/mysql-card-grade-return/README.md#page-replay)、[进度与回执表](../../labs/mysql-card-grade-return/feed_schema.sql)和[回环 HTTP 到榜单的断言](../../labs/mysql-card-grade-return/verify_feed.py)。未接真实市场或 BI。

<a id="snapshot-publication"></a>

## 行情总数对但榜单少一张：区分逐页成功和全量发布

**解决什么？** 逐页登记解决重试和重复，不保证动态分页没有跳过仍在源站的记录。分开校验页面写入与整批覆盖。

**怎么用？** 上游保证稳定快照时才用全量发布：按该令牌读取完整页集，写入新批次，核对后原子切换榜单指针。仅有实时偏移时，可保留观测并明确标为部分；不要按未看见的记录做全量删除。令牌过期或中途变化时保留上次可信版本，重新开批，不拼页。

[真实回环 HTTP + MySQL 8.0.46 运行结果](../../labs/mysql-card-grade-return/README.md#snapshot-publication) · [断言](../../labs/mysql-card-grade-return/verify_snapshot.py) · [表结构](../../labs/mysql-card-grade-return/snapshot.sql)。实测总数和唯一数都为 6 仍漏一项、拒绝不可信批次以及切换后旧任务不能覆盖；收益是合成数据，未联调实际供应商或 BI。

<a id="paid-freight"></a>

## 行情同时有两份运费，能直接算成交到手价吗？

**不能按字段名猜。** 采集 Go 服务保留两份候选的原始值，但不更改商品成交价。先确认该记录的确为成交、商品金额不含运费，再按市场和成交号读取已核验、同币种的最终单笔运费，才计算含运费到手价。没有凭证就未知，免邮必须有实付零证据。挂牌、税费、合并订单运费分摊不混算。

[接入与运行](../../labs/go-card-feed-intake/README.md#paid-freight) · [金额函数](../../labs/go-card-feed-intake/delivered.go) · [回环核对](../../labs/go-card-feed-intake/delivered_test.go)。合成成交商品价 125.00，候选 0 或 9.90 均不采信；实付 8.50 得 133.50，真实免邮得 125.00，挂牌无到手成交价。未验真实市场字段或结算账单。

<a id="title-number"></a>

## 标题写 266，标签是 0266，为什么还会自动挂价？

**建议** 仅当渠道规定标题最后一个空白分隔字段必须是完整卡号时，启用 [stage_tag_rows 的 require_final_number](../../labs/rapidfuzz-card-catalog-gate/verify_page.py)。样本中两种编号对应不同卡，但标题相似度仍达 94.118。仅提高阈值无法表达编号必须相同的规则。

Go 用回环 HTTP 取成交页。Python 按事件号核对独立标签行，检查原文尾号，再用 RapidFuzz 和完整目录匹配。自由标题渠道沿用默认策略，避免把末尾年份或评级当卡号。可信唯一来源映射可以直接使用。尾号相同也不能替代版本和评级核验。

按[运行方法](../../labs/rapidfuzz-card-catalog-gate/README.md#title-number)执行 [回归](../../labs/rapidfuzz-card-catalog-gate/verify_tags.py)。遇到 title_number_mismatch 时保留旧榜、暂停该页，回查来源修正后重读。重复计算得到同样两条内存明细。并发落库仍需来源与事件号唯一约束、版本冲突处理及整批事务。

2026-12-27，Go 1.24.2、RapidFuzz 3.14.7，本机合成成交页与标签联调。未验证真实卖家格式、数据库入账或排行榜发布。
