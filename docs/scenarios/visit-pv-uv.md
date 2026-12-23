# 首页访问看板：未登录只算次数，登录人数跨天去重

**解决什么业务问题？** 今天和昨天各有 2 个登录用户访问首页，其中一个人两天都来。选两天时是 3 人，不是 4 人。未登录记录能计访问次数，但不能当作已知访客身份证明。

**建议怎么使用？** 已有 MySQL 访问明细且规模允许时，用同一个页面和日期范围过滤。同一口径的访问次数可以跨日相加；登录人数在所选范围内按会员 ID 重新去重，未登录只算次数。如果埋点已在 ClickHouse，优先用原库做同口径精确统计，不必搬到 MySQL。

| 方案 | 何时选择 | 实测范围 |
| --- | --- | --- |
| MySQL 明细精确统计 | 数据量适合关系库查询，又需要点开核对明细和精确人数 | [MySQL 8.0.46 例程](../../labs/mysql-visit-pv-uv/README.md)：筛选、北京时间、空日、重投、日与区间人数 |
| MySQL 按店铺会员去重 | 会员号仅在店内唯一；身份缺字段单列，不改计未登录 | [多店首页口径](#tenant-member-uv) |
| Redis HyperLogLog | 只需要轻量的登录人数估计、已有稳定 ID 且能接受误差 | [Redis 合并独立实验](../components/search-cache.md#hyperloglog-独立访客估算)：跨日应合并集合，非 MySQL 联调；未登录次数单独保留 |
| ClickHouse 明细精确聚合 | 埋点数据已落 ClickHouse，直接查明细并按区间计算 `uniqExact` | [ClickHouse 22.8.5.29 Server + 26.11.1.1 嵌入式例程](../../labs/clickhouse-visit-pv-uv/README.md)：NULL/0、重投、跨天、页面过滤及旧版粒度标记，分别实测；未接 Quick BI |

## 接到看板

埋点入口记录访问时的登录身份；网络重发用原事件 ID，保留两次真实访问的不同 ID。用 UTC 落库，展示和每日分组用北京时间。把 [SQL](../../labs/mysql-visit-pv-uv/report.sql) 的日行用在趋势图，区间行用在顶部；日期选择 12 月 7–9 日，传 SQL 的结束日是 12 月 10 日，不包括 10 日零点。对日列做求和前分清指标：次数可以相加，精确人数不可以。

```sh
sh labs/mysql-visit-pv-uv/verify.sh
```

2026-12-09 托管 Debian 13 x86_64、CPython 3.12.16、MySQL 8.0.46。合成首页数据 8 次，其中登录 5 次、未登录 3 次；每日登录人数 2、2、0，而整段只有 3 人。已测空日、重复事件、北京时间边界、页面筛选与口径；未修改现网埋点或 BI 看板，也未验证采集缺口或规模化性能。

如果接的是 ClickHouse，用[相应查询](../../labs/clickhouse-visit-pv-uv/report.sql)绑定页面和北京时间区间。这个无版本查询按同内容重投去重。若事件能修正且带版本，先查[同版本冲突](#revision-conflict)，再[重算当前事实](#revision-rollup)。趋势没有日行时先确认采集完整再补零；顶部区间人数不要累加日行。运行 `sh labs/clickhouse-visit-pv-uv/verify.sh` 复现 8 次、登录人数 3。

如果是旧版 22.8.5.29，保留 SQL 的 `group_by_use_nulls=1`，用空日期区分区间行。此版实测原 `GROUPING(day)` 写法会把汇总标成 1970-01-01，虽然 SQL 本身不报错。复现：`sh labs/clickhouse-visit-pv-uv/verify-server.sh`。

<a id="function-scope"></a>

## 点击排行：同名放一起，不一定合成一行

**解决什么业务问题？** 看板想让同名功能挨着显示。有些入口同名却是不同动作，也可能复用同一编号。如果按名称或编号汇总，首页、进入小程序、背包、订单都可能被算错。

**建议怎么使用？** 只是调整显示时，按功能名排序，保留「入口／页面 + 功能号 + 动作号」作行标识，不改口径。确实要合成一行时，先确认原始动作的业务含义和会员 ID 是否通用；只把确认等价的动作映射到同一个指标键，从明细重新算登录人数，不能加各入口的人数。

[ClickHouse 运行教程](../../labs/clickhouse-visit-pv-uv/README.md#function-scope) · [查询 SQL](../../labs/clickhouse-visit-pv-uv/function-report.sql)覆盖相同名称、编号复用、同会员跨入口和映射冲突。例程用合成编号说明风险，不确认任何现网埋点的等价关系。若数据已在 MySQL，可用相同复合键关联并按范围 `COUNT(DISTINCT member_id)`；本小节只实测 ClickHouse，另外可参考[既有 MySQL 去重实验](../../labs/mysql-visit-pv-uv/README.md)。

<a id="retry-current-read"></a>

## 一次访问重投，为什么唯一键报重复，旧快照却查不到？

接口已用事件 ID 去重，但重投事务先读过旧快照；另一事务刚提交原事件。InnoDB 的插入能撞到当前唯一键，随后原来的普通 SELECT 却仍可能看不到这条记录。不要据此把原样重投误报成内容冲突。

在写入的短事务内，仅在期望的事件唯一键重复后，按原键做当前读（本例 `SELECT … FOR SHARE`），比对原页面、发生时间、访问时身份：一致回成功重投，内容不同才回冲突。若当前读也没有找到原行，按保留策略与并发删除核对，不能假定是内容冲突。不转写原记录，不把游客后来登录的会员 ID 回填到原访问。另一种接法是缩短重投写入事务，或明确开一个新事务重新查询；使用哪个取决于服务接入和并发纠错要求。

[MySQL 8.0 例程](../../labs/mysql-visit-pv-uv/README.md#retry-current-read)复现普通快照误判；修正后同 ID 同内容返回重投、换身份返回冲突，而看板只新增 1 次真实游客访问，登录人数不变。这个当前读只用在写入判重，不用于看板查询；未验证 ClickHouse、消息投递、服务框架和生产保留策略。

<a id="revision-rollup"></a>

## 埋点已确认要改日期、页面或撤销，旧报表怎么纠正？

普通增量物化视图只收到新版插入，不会自动从旧桶扣 PV 或移除旧 UV 成员。ClickHouse 明细保留稳定事件 ID 与版本。先确保同一事件在同一版本上只有一份规范化内容，再取整条最新事实，最后筛北京时间、页面和有效标记。低到中量先从权威明细重算；需降成本再考虑[按受影响日期与页面重建精确 UV 状态](#uv-bucket-rebuild)。更正不是游客后来登录，也不是原样消息重投。

[ClickHouse 22.8.5.29 真实 Server 对照](../../labs/clickhouse-visit-pv-uv/README.md#revision-rollup) · [查询](../../labs/clickhouse-visit-pv-uv/revision-report.sql) · [例程](../../labs/clickhouse-visit-pv-uv/verify_revision.py)：两日首页 5 PV/3 登录访客更正为 3/1；先过滤旧日期或只合并目标表都不正确。

<a id="revision-conflict"></a>

## 首页埋点同一版本出现两个页面或两个身份，今天的看板能发布吗？

先保留上次成功结果。相同事件和版本只允许规范化后完全一致的重投。来源不能保证这一点时，在看板刷新作业中先封存整批明细，运行[冲突 SQL](../../labs/clickhouse-visit-pv-uv/revision-conflicts.sql)。日期、页面、身份和有效性都要比较。先筛首页会隐藏另一页的证据，`argMax` 也不能判断并列记录中哪份正确。

[发布例程](../../labs/clickhouse-visit-pv-uv/verify_publication.py)采用单发布者、单节点、固定报表范围。整批无冲突才在同一份输入上重算，日行和区间行一起切换。有冲突就回查采集来源，用更高批次重建可信完整输入。即使补了更高事件版本，这个严格策略也会拦住有历史冲突的批次。已有可信去重保证可省去整批检查，避免额外扫描与存储。

本机已有 22.8 镜像时运行 `python3 -B labs/clickhouse-visit-pv-uv/verify_docker.py --publication`。[运行入口](../../labs/clickhouse-visit-pv-uv/verify_docker.py) · [2026-12-14 ClickHouse Server 22.8.21.38 证据](../../labs/clickhouse-visit-pv-uv/README.md#revision-conflict)。提前筛选只发现 2 组，完整检查发现 5 组。旧版区间 PV/登录 UV 保持 3/1，核对重建后为 4/2，同批重试和旧批重放均未切回。未验证并发发布、多分片或 Quick BI。

<a id="coverage-gate"></a>

## 首页看板缺了一天，能直接补 0 吗？

**先核实上游是否已经结算这一天。** 明细表没有记录时，断流和零访问会给出相同的区间数值。如果来源无法证明完整，保留上次发布的结果，标出数据截止时间和待核对状态。首次刷新没有旧版时显示暂无可信结果。单靠同版本无冲突、总行数相等或区间行存在，都不能证明没有漏采。

- 已有可信完整快照，只需有访问的日期时，沿用[冲突检查与整批切换](#revision-conflict)。需要连续日线时可在确认完整后补日历。
- 单来源、小规模、可提供独立版本清单时，在原刷新作业中调用 [`publish_covered`](../../labs/clickhouse-visit-pv-uv/verify_coverage.py)。先检查同版本冲突，再按[清单差集 SQL](../../labs/clickhouse-visit-pv-uv/coverage-check.sql)核对整批历史，包含撤销和移出首页的记录。只有批号、结算日、清单条数和每个版本内容都对得上，才给缺失日期补零、复核日行及区间行并一起发布。代价是额外保存和扫描全量版本。
- 对账失败时，回查来源并用更高批号重建完整输入。不要把收到的明细反向当作独立清单。如果两端一起漏掉同一事件，仍需采集侧另行证明。多发布者需另行协调，不依赖这里的单写者重试判断。

本地已有 ClickHouse 22.8 镜像时，运行 `python3 -B labs/clickhouse-visit-pv-uv/verify_docker.py --coverage`。[运行入口](../../labs/clickhouse-visit-pv-uv/verify_docker.py) · [2026-12-15 单节点 22.8.21.38 证据](../../labs/clickhouse-visit-pv-uv/README.md#coverage-gate)。漏撤销且总数相同仍保留第 2 批。补全后区间从 3 次访问改为 2 次，登录人数仍是 1。6 个版本全漏时保留第 7 批，完整撤销后才发布全零。上游回执为测试输入，未验证真实采集链路。


<a id="uv-bucket-rebuild"></a>

## 日 UV 没变，为什么两天的登录人数可以变？

日 UV 只是集合大小。第 1 天 A、B 改成 B、C，第 2 天还是 A，日趋势不动，两天人数从 2 到 3。已有精确状态时，先查更正影响的旧、新日期与页面，从权威事实重建这些桶，不在旧集合上单向补加；然后让趋势和顶部卡片读同一版。规模允许就直接算权威明细，不必引入状态表。

[真实 ClickHouse、运行命令及对照](../../labs/clickhouse-visit-pv-uv/README.md#uv-bucket-rebuild) · [同一版本读取日与区间 SQL](../../labs/clickhouse-visit-pv-uv/uv-state-report.sql)。未改 Quick BI；本例未验证跨查询混版、多发布者或扫描量收益。

<a id="screen-depth"></a>

## 首页第 6、7 屏：区分有记录的人和达到深度的人

**解决什么？** 「7」是屏序号，不是人数。两个人都报告第 7 屏，不应按深度去重成一人；有人只报告第 7 屏，也不能据此补出第 6 屏的曝光。

**怎么用？** 先确认 1009 上报的是逐屏还是深度。保留「第几屏有记录／登录去重人数」；需要深度阈值时另算每人最高报告。用独立稳定回执防重，只计指定页面与功能，1013 不混入、匿名只算次数。

[ClickHouse 22.8 真库结果与命令](../../labs/clickhouse-visit-pv-uv/README.md#screen-depth) · [查询](../../labs/clickhouse-visit-pv-uv/screen_depth.sql) · [测试断言](../../labs/clickhouse-visit-pv-uv/verify_screen_depth.py)。合成第 6 屏有记录 1 人，达到 6 屏 2 人，未验证真实埋点或改动看板。

<a id="mysql-source-seal"></a>

## 上游 MySQL 已封账，ClickHouse 等量漏撤销也先不发布

只有采集侧能为批次及日期声明完整时，才从独立提交的 MySQL 封账表取清单，按批号与 ClickHouse 接收记录做双向版本核对。切勿从后者反推前者，也不要用总数代替差集。错批保留旧看板；完整新版才补零。同一去重身份跨日的逻辑不变。若已有可信文件清单，可用[单 ClickHouse 反例](#coverage-gate)，不必新建 MySQL。

[真实 MySQL＋ClickHouse 运行结果](../../labs/clickhouse-visit-pv-uv/README.md#mysql-source-seal) · [运行入口](../../labs/clickhouse-visit-pv-uv/verify-upstream.sh) · [封账表](../../labs/clickhouse-visit-pv-uv/upstream-seal.sql) · [批次和测试](../../labs/clickhouse-visit-pv-uv/verify_upstream.py) · [差集 SQL](../../labs/clickhouse-visit-pv-uv/coverage-check.sql)。4 条对 4 条仍因漏撤销拒发；修复后首页从 3 PV/2 UV 到 2 PV/1 UV。两库真实联调，采集和交付事件为合成输入。

<a id="tenant-member-uv"></a>

## 跨店两个会员都叫 23，首页登录人数怎么算？

先选口径：店铺会员用 `(shop_id, member_id)` 精确去重；跨店自然人需要可信统一 ID。直接拼接会把 (1,23) 与 (12,3) 合为一个。MySQL 8.0 实测两天共 8 次（未登录 2、登录 6）；登录中 2 次缺完整身份，已识别去重人数 3，不等于日 UV 相加的 4。不要把缺身份登录改成游客。

[接入与运行](../../labs/mysql-visit-tenant-member-key/README.md) · [统计 SQL](../../labs/mysql-visit-tenant-member-key/report.sql) · [逐身份验证](../../labs/mysql-visit-tenant-member-key/check.py)

<a id="mysql-channel-rollup"></a>

## 首页分渠道统计，为什么未知渠道和总计都成了空？

MySQL 的真实 NULL 渠道和 ROLLUP 总行都可产出 NULL，使用 `GROUPING(channel_code)` 单独标记。明细只展示渠道行，顶部取真实汇总行重新去重，不把 App 和 Web 的登录人数相加。未登录单列次数，不参与人数；加渠道条件后顶部也变成筛选范围内的汇总。

[接入与运行实测](../../labs/mysql-visit-channel-rollup/README.md) · [按店和时间绑定的 SQL](../../labs/mysql-visit-channel-rollup/report.sql) · [核对断言](../../labs/mysql-visit-channel-rollup/check.py) · [隔离脚本](../../labs/mysql-visit-channel-rollup/verify.sh)。真实 MySQL 验证未知 2 次 1 人、全部 7 次 2 人；未接 Quick BI 或实际埋点。

<a id="epoch-home-day"></a>

## 同一批首页明细换个 MySQL 连接，凌晨访问为什么少算？

埋点列已是 Unix 秒时，不把 `DATE(FROM_UNIXTIME(...))` 的会话日期当作报表日期。由看板入口按北京时间换算本日和次日零点为整数，查询原始秒列的 `[起始, 结束)`。区别于上面的 UTC DATETIME 明细查询；列类型不同不要混接。已按 IANA 名称计算但 MySQL 时区表不可用时，NULL 不等于没有访问。

[接入与验收](../../labs/mysql-home-visit-day/README.md) · [统计 SQL](../../labs/mysql-home-visit-day/report.sql) · [启动](../../labs/mysql-home-visit-day/verify.sh) · [边界和真实双会话断言](../../labs/mysql-home-visit-day/check.py)。2026-12-21，MySQL 8.0.46 隔离数据：旧 SQL 在 UTC/+09 会话分别为 2/2/0 和 5/3/1，两处正确值都是总访问 4、登录人数 2、游客访问 1。未连接 Quick BI 或真实采集；报表空日是否可显示零，另看[采集完成](#coverage-gate)。

<a id="occurrence-identity"></a>

## 事件列是动作编号，订单访问如何去掉重发？

先确认字段的含义。假如 907/1 标记「打开订单」，它能筛选订单访问，却不能识别一次访问；每次落库分配的新主键也不一定能防重。采集端为每次真实访问分配发生号，重发复用，并携带编号的来源。MySQL 用「来源＋发生号」判同一次访问、按动作算次数，再按统一会员号算登录人数。没可信发生号的历史数据只报记录次数，不猜重投。

[接入与运行](../../labs/mysql-visit-pv-uv/README.md#occurrence-identity) · [统计 SQL](../../labs/mysql-visit-pv-uv/occurrence-report.sql) · [合成输入与断言](../../labs/mysql-visit-pv-uv/check-occurrence.py) · [隔离脚本](../../labs/mysql-visit-pv-uv/verify-occurrence.sh)。MySQL 8.0.46 实测 4 条订单记录是 3 次访问（游客 2、登录 1）；背包另算 1 次。相同发生号内容冲突时不发新版；未核实现网采集字段。

<a id="mysql-entry-cohort-depth"></a>

## 首页跨过北京时间零点才刷到第 7 屏，算前一天还是后一天？

**看分母是谁。** 如果分母是当天进入首页的访问，就按进入时间归日，并把随后观测窗内的滑屏归到这次访问，即使已经跨日。按同一租户和访问号关联，先求每次访问最大屏号，再计算「达到次数」和「达到的登录人数」。游客只算次数，不把次日再次进入误算在昨天。若要看哪一天发生了曝光，则以屏幕事件日统计，不用入口日口径。

[MySQL 接入、命令和实测](../../labs/mysql-visit-depth-cohort/README.md) · [查询](../../labs/mysql-visit-depth-cohort/report.sql) · [夹具和断言](../../labs/mysql-visit-depth-cohort/check.py)。合成当日 6 次入口，正确达到 7 屏 3 次，按采样日期裁掉跨日则 2 次，只按访问号不验时间窗口则 5 次。不是采集封账或 Quick BI 联调。

<a id="epoch-unit-contract"></a>

## 首页旧埋点用秒、新格式用毫秒，怎样避免跨日少算？

**解决什么问题？** 改版前后原始时间戳单位不同。只拿秒级阈值扫列，会漏掉毫秒数据；把错报单位的记录按长度猜回去，也无法证明采集正确。

**建议怎么使用？** 收件时保留原值和来源格式版本；MySQL 先按该版本的单位与允许日期范围核对，再转整数毫秒。异常留待复核，不发布不完整的批次。规范化后按北京时间日区间过滤，区间含当天零点、不含次日零点。若访问本身跨零点，第七屏归属仍看入口日，不用屏事件时间重新归访。

[接入、运行及结果](../../labs/mysql-visit-epoch-units/README.md) · [规范化 SQL](../../labs/mysql-visit-epoch-units/normalize.sql) · [MySQL 实测](../../labs/mysql-visit-epoch-units/verify.py)。MySQL 8.0.46 实测两个会话时区输出相同，识别五条异常；更正后该日计入 8 条。只验合成导入，不接 Quick BI 或真实采集。
