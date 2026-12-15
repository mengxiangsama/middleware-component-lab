# MySQL：球星卡按同评级算涨跌，再用最新价分档

**解决什么业务问题？** 同一张卡的 PSA 9 从 ¥450 涨到 ¥500，PSA 10 从 ¥900 涨到 ¥1000。如果只按卡 ID 拿两个时段的最后成交，会把上一段的 ¥900 与当前的 ¥500 混成“下跌 44.44%”，两档其实都上涨 11.11%。

**怎么用？** 先固定市场和币种，在每个「卡片＋评级公司/等级」序列中取区间内最后一笔有效成交与区间前最后一笔有效成交，再按选出的**最新成交价**划分价格档。不把价格档当成历史成交筛选条件，也不拿 `ANY_VALUE(grade)` 猜最新那笔的评级。

## 各步接入

1. 交易入库保存真实成交时间、稳定成交 ID、标准化评级、市场、币种以及精确金额。样例将评级公司和等级组成一个键，例如 `PSA:9` 与 `BGS:9` 不同；缺评级是未知，排除在同评级榜之外，不自动等同裸卡。若同评级仍有签字、版本或品相差异影响可比性，应先补入身份键。本例仅取已完成且已知正价的成交。
2. 报表把所选业务日期换成 UTC 的左闭右开时间段，绑定 `start`、`end`、`market`、`currency`。入口校验开始时间早于结束时间。数据库按时间和成交 ID 倒序，取区间内最后一笔及严格早于开头的历史最后一笔；同时间按 ID 稳定决胜。标题取最新那一行。若没有同评级历史，报“无可比前价”，涨跌留空，不当作 0%。
3. 确认业务要筛的是“**最新价格所属档**”，随后在外层使用 `band`，不指定就看全部。人民币例子的 `mid_min=500`、`high_min=1000` 得到 `[0,500)`、`[500,1000)`、`[1000,+∞)`。参数应由服务端校验为同币种且单调递增。¥500 只进中档，¥1000 只进高档；¥499.99 的前价仍参与中档最新价的比较。换币种或调整产品档位时，不沿用人民币阈值。
4. 入口用参数绑定，不用字符串拼 SQL；本例以两位百分比排序，同值按卡片和评级定序，无前价行放末尾。若只要有涨跌的榜单，可另排除无前价。生产索引与扫描范围按实际规模测，不把合成小表当成性能证据。

若产品要的是“某个价档内成交次数、均价”，可先对**成交行**分档再聚合，那是另一项统计，不能命名为按最新价筛选的同评级涨跌。混合评级概览可显示成交量与价格跨度，但不标成同评级涨跌。若只看日末估值，则走[日末价场景](../../docs/scenarios/card-price-as-of-day.md)，前日沿用不代表有新成交。

## 从仓库根目录运行

```bash
sh labs/mysql-card-grade-return/verify.sh
```

需非 root、Python 3（保留断言）、pip 和 curl。[Linux x86_64](../mysql-commission-settlement/mysql-env.sh) 另需 dpkg-deb、sha256sum，[macOS arm64](../mysql-commission-settlement/mysql-macos-env.sh) 另需 tar、shasum。脚本下载固定的 MySQL 和驱动，无需 Docker。脚本用 [建表与合成成交](fixture.sql)、[可绑定参数的查询](ranking.sql)，断言旧混算对照、各评级的结果、各价格档、时间边界与无前价结果。官方资料：[窗口函数](https://dev.mysql.com/doc/refman/8.0/en/window-function-descriptions.html)、[GROUP BY 与 ANY_VALUE](https://dev.mysql.com/doc/refman/8.0/en/group-by-handling.html)、[范围比较](https://dev.mysql.com/doc/refman/8.0/en/comparison-operators.html)。

## 验证记录

2026-12-11 北京时间，托管 Debian Linux x86_64 / CPython 3.12.16 / PyMySQL 1.1.2 / MySQL 8.0.46 InnoDB 回环 TCP/TLS。合成数据得到：

| 对比口径 | 前价 → 最新价 | 显示结果 |
| --- | --- | --- |
| 只按卡片，跨评级误配 | ¥900 → ¥500 | −44.44%（错误对照） |
| PSA 9 | ¥450 → ¥500 | +11.11%，仅中档 |
| PSA 10 | ¥900 → ¥1000 | +11.11%，仅高档 |
| 另一张同评级卡 | ¥499.99 → ¥500 | 两位小数显示 0.00%，实际前价仍在；提前对成交行筛中档则前价丢失 |
| BGS 9，只有 PSA 9 的历史 | 无可比前价 → ¥499.99 | 无涨跌，只低档 |

另外核对同毫秒时较大成交 ID 的标题与金额一起选出，交易刚好在开始时计入、恰在结束时排除，未知评级、非正价、取消单、其他市场和币种被排除。未验证实际数据是否混档、采集覆盖、量级与索引性能、MyBatis 接入、ClickHouse 兼容性或 BI。

<a id="page-replay"></a>

## 两页卡价有重叠，补采时怎样保住前价和已发布的成交？

**解决什么业务问题？** 第一页的 900 元成交在下一页又出现，格式改为 900.0000。还有一次，第二页前两笔是新成交，页尾却把已登记的成交改成挂牌。直接按行提交会留下半页，忽略所有重复键又会把冲突当成成功。

**建议怎么使用？** 对能保证来源编号不可变、顺序稳定的小页，先完整拉取，再用一个短事务登记该页。将[同评级涨跌场景](../../docs/scenarios/card-grade-return.md#page-replay)中的 Go 校验、PyMySQL 写入和上方窗口查询连起来。已有标准成交表时只需原查询。若同一编号允许合法改变状态或修订，需另定版本与撤销规则。

### 复现

除上方运行依赖外，需 Go 1.23 或以上的本地工具链，从仓库根执行。无需 Go 第三方模块、市场账号、常驻服务或 Docker。

```sh
sh labs/mysql-card-grade-return/verify.sh --feed
```

[脚本](verify.sh)构建 [Go 读取命令](../go-card-feed-intake/cmd/grade-page/main.go)，[联调例程](verify_feed.py)在随机回环端口提供合成 JSON。每次调用 Go 的 [Fetch](../go-card-feed-intake/feed.go)，经过标准输出把完整页传给 Python，PyMySQL 通过回环 TLS 写入独立 MySQL。例程在退出前用新连接核对进度、回执、成交和榜单。进程与数据目录随后清理。

### 项目接入和恢复

1. **固定契约。** 本例合成来源 `lab-cn-v1`、市场 `LAB`、币种 CNY，状态 100 表示成交，200 表示挂牌，成交时点按 UTC+08 转 UTC。用 `CATALOG` 代表可信、固定的事件到内部 ID、卡片、评级映射。源编号是 ASCII 字符串，`01` 与 `1` 不合并。未知编号或未决状态阻断整页。金额用整数万分单位转 Decimal，超出 `DECIMAL(14,4)` 或解析后的成交时刻无法用 `DATETIME(3)` 精确表示时拒绝。
2. **建立进度。** 在 [card_sale 表](fixture.sql)之外建立[来源进度与回执表](feed_schema.sql)，每个来源预建一行，页号从 0 开始，摘要初始为 NULL。网络拉取和校验完成后，用一条空闲专用连接调用 [`apply_page`](feed_import.py)。它锁定来源的进度行，只允许下一页或刚提交的同一页。末页重试要求按原顺序计算的规范事实摘要一致。过旧、跳页、同页变更均停止。来源须保证稳定翻页，进度号本身无法检测上游删行或漂移。
3. **核对身份再写。** 回执键为来源和原始事件号。比较内部映射、分类、四位主金额及成交 UTC 时刻。挂牌也登记回执，不入成交表。辅助美元价、无关扩展、挂牌时间不参与本榜的相等判断。相同成交出现时还要锁定并逐列核对真实成交行。业务字段冲突、回执不符或数据库异常均回滚，不能吞掉 1062。只有全页完成才同事务推进进度。采集写入必须共用该入口。
4. **处理失败。** 确认未提交后重试原页。提交结果未知先重连读进度，最近一页相同可重放，若已推进更远则先核对历史回执。数据冲突需先按原始凭证核查映射和价格，不能擅自覆盖。仅修正未提交的错误页时可以重交。已发布的数据修订和整批可见性仍需版本化策略。

### 2026-12-15 联调证据

macOS 26.5 arm64、Go 1.24.2、CPython 3.13.7、PyMySQL 1.1.2、MySQL 8.0.46 InnoDB。直接下载和预取依赖均通过。核对下面的输出。

```text
PASS page 1: 01 and 1 distinct, 3 receipts, 2 sales, no listing on board
PASS 4 late conflicts rolled back, skipped page blocked, 4 invalid inputs rejected; cursor=1
PASS unmapped event rejected; unrelated duplicate key 1062 rolled back the whole page
PASS concurrent page 2: APPLIED + REPLAY, retry unchanged, 5 receipts, 4 sales, cursor=2
PASS PSA:9 499.9999 -> 500 MID +0.00%, PSA:10 900 -> 1000 HIGH +11.11%
PASS damaged sale blocked replay, verified fixture repair restored the same board
```

第一页两笔前价和一条挂牌，当前榜单为空。第二页两笔新成交后分别放入改价、成交改挂牌、改时刻及挂牌改成交，四次独立复查都回到第一页。另测金额过大、时间精度超限、未知状态与同页重号。更正后的第二页包含两笔新成交以及重叠的一笔旧成交和一条挂牌。两个数据库连接同步提交相同页面，得到一次新增和一次重放。再次读取同一事实并改变价格小数尾零，结果不变。

核对 [ranking.sql](ranking.sql) 在 UTC 日期 2026-12-02 的结果。PSA 9 在区间前 1 毫秒的 499.9999 和边界上的 500 配对，实际上涨 0.0001 元，百分比四舍五入显示 0.00%。PSA 10 单独从 900 涨到 1000。例程还临时把已提交的测试成交改为 1，已有回执仍不能令重放成功，按已知样本修复后再核对整张榜。

未覆盖真实来源、直接使用 Go 数据库驱动、真实断线、动态分页快照、多来源 ID 分配、历史更正发布、性能或 BI。参考 [Go HTTP Client](https://pkg.go.dev/net/http@go1.24.2#Client)、[InnoDB 锁定读](https://dev.mysql.com/doc/refman/8.0/en/innodb-locking-reads.html)、[写入与重复键锁](https://dev.mysql.com/doc/refman/8.0/en/innodb-locks-set.html)、[精确数值](https://dev.mysql.com/doc/refman/8.0/en/fixed-point-types.html)和 [PyMySQL 事务示例](https://pymysql.readthedocs.io/en/latest/user/examples.html)。

<a id="snapshot-publication"></a>

## 页数和去重后总数都对，卡片榜仍少了一张

**解决什么？** 第 1 页拿到 A、B 后，源站移除 A、加入 X。随后两页返回 D、E 和 F、X。总数仍是 6，去重也有 6 张，但仍在源站的 C 被跳过；合成榜错误地以 D（+1%）排首，而不是 C（+5%）。

**怎么用？** 只有来源明确提供稳定快照或完整导出时，才按全量刷新发布。先拿绑定筛选和排序的快照，再用同一快照读每页，把数据写到隔离批次。全部页的覆盖和身份都能核对后，在 MySQL 短事务里切换公开批次；读取榜单只从已经发布的一批取数据。

1. 来源负责冻结范围和排序，本例的合成服务保证同一令牌下得到 B、C／D、E／F、X，并回传固定总数。HTTP 客户端把令牌带入每页并检查响应，页面成功、数量一致或普通游标本身都不能证明覆盖。
2. 抓取过程不占用长数据库事务。MySQL 暂存行用「批次＋来源编号」唯一键。示例每页写完提交，但旧指针仍可读。全部页齐后用 `UPDATE ... WHERE batch_id = 启动时记录的版本` 切换，防止旧任务覆盖新发布；失败批次不切指针。
3. 令牌缺失、换代、过期或完整性检查不通过，保留上一版。令牌过期后要重新开启新快照，不拼接旧页。只有普通实时 offset 的来源，可另存部分观测，但不要用缺失记录做全量删除，也不要标为全量刷新。
4. 示例只用预设收益做排名门禁，不把挂牌当成交，也不改[真实同评级计算 SQL](ranking.sql)。生产接入时还要按来源和查询范围分开版本、定义分页末尾与去重口径，并为读取和清理批次定保留期限；大型榜单应在发布前生成可核对的完整版本。

执行 `sh labs/mysql-card-grade-return/verify.sh --snapshot`，复用上方 MySQL 依赖，不需要 Go、第三方市场账号或 Docker。[表结构](snapshot.sql) · [回环 HTTP 与数据库断言](verify_snapshot.py)。Python 回环服务器只用于合成来源，不作生产 HTTP 服务。

2026-12-15 在 OpenAI 托管 Debian 13 x86_64、CPython 3.12.16、PyMySQL 1.1.2、MySQL 8.0.46/InnoDB 验证：实时偏移 6 条、去重 6 条仍漏 C；无令牌、第二页 HTTP 410、令牌漂移均保留旧版；真快照发布 6 条后，另一数据库连接读到 C（+5%）为第一，旧批次尝试发布被挡。未验证真实卡价平台、真实成交状态、Go 接口改造、BI、连续恢复或大批吞吐。

参考：[MySQL 锁定读](https://dev.mysql.com/doc/refman/8.0/en/innodb-locking-reads.html)、[MySQL 8.0.46 官方源码](https://github.com/mysql/mysql-server/tree/mysql-8.0.46)、[偏移分页局限的官方示例](https://developer.zendesk.com/documentation/api-basics/pagination/understanding-the-limitations-of-offset-pagination/)。后者不是任何卡价平台的契约。
