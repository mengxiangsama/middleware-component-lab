# ClickHouse：未登录访问只算次数，跨天登录人数重算

**解决什么业务问题？** 原始埋点已在 ClickHouse。看板想展示总访问次数、未登录访问次数和登录访问人数；跨两天时同一个账号只算一人，重投不能多出一次访问。

**建议怎么使用？** 不必为了看板将日志同步到 MySQL。查询先按页面和北京时间筛选，将未登录的 NULL 或确认代表匿名的 0 统一成 NULL，再消除同内容重投。用 `count()` 和 `countIf` 算访问次数，用 `uniqExact(member_id)` 算所选范围内登录人数；不要用 `ifNull(member_id, 0)` 后算人数，也不要求和日 UV。

## 接入与运行

1. 埋点明细用 UTC 时间，访问时确定账号身份。最小字段是 `page`、稳定的 `event_id`、`visited_at DateTime64(6, 'UTC')` 和 `member_id Nullable(UInt64)`。[测试建表和数据](verify.py)使用 MergeTree。旧表如果存 Unix 秒或已有页面映射，先核实其类型、单位、匿名标记与事件 ID，再映射到这四列；不能把现有自增日志行 ID 无条件当成重送时不变的事件 ID。
2. 数据服务对 [报表 SQL](report.sql) 绑定页面和开始/结束日期；12 月 8–9 日的参数是 `home / 2026-12-08 / 2026-12-10`。结束日期不含当日零点。先在服务端验证日期和区间上限。
3. 看板趋势使用 `DAY`，顶部卡片使用 `PERIOD`。没有观测到访问的日期没有日行，完整性已确认时可以连接日期维表补 0；如果采集状态未知，不能把缺失说成 0。可更正的埋点有独立来源清单时，见[先对账再补零](#coverage-gate)。

同事件 ID 的页面、时间和登录身份必须在采集侧保持不变。SQL 只折叠规范化后相同的行，不会把改了身份或时间的两笔强行选一笔；实务中应在入口拒绝或隔离这种冲突。这个无版本查询不检测内容冲突。可更正且有权威版本的来源，先看[同版本冲突检查与整批拒发](#revision-conflict)。没有稳定事件 ID 时，应先明确表中一行是否就是一次访问，不要用会员和秒时间替代事件 ID，否则两次真实点击可能被吞掉。

```sh
sh labs/clickhouse-visit-pv-uv/verify.sh
```

依赖 Python 3.12 和 [固定 wheel 版本](requirements.txt)，无需 Docker 或服务端访问。2026-12-09 在托管 Debian 13 x86_64 实跑，chDB 4.5.1 / ClickHouse 引擎 26.11.1.1，嵌入式 MergeTree。合成明细如下：

| 范围（北京时间） | 总次数 | 登录次数 | 未登录次数 | 登录人数 |
| --- | ---: | ---: | ---: | ---: |
| 12-08 | 5 | 3 | 2 | 2 |
| 12-09 | 3 | 2 | 1 | 2 |
| 整段 | 8 | 5 | 3 | 3 |

同一会员两天都来，日人数相加变 4；把匿名当成 ID 0 做精确去重也会错误返回 4 人。直接数原始行会把两次重投算入，变成 10 次。还核对了北京时间零点前后微秒、另一页面、空页面和缩窄日期。两个不同事件 ID 即使同一会员在同一微秒访问，也保留两次。

以上为嵌入式引擎证据；独立 Server 验证见下。未联调 Quick BI、真实埋点、分片或性能。`uniqExact` 需要为不同会员保存状态，先在目标版本与数据量上核实成本；有近似误差容忍时再比较 Redis HLL 等方案。

### 旧版 22.8 Server 实测：SQL 能运行，不等于行标签对

在官方 Linux x86_64 Server **22.8.5.29** 上，用 HTTP 参数 `param_page`、`param_start_day`、`param_end_day` 执行同一查询。旧版接受原来的 `GROUPING(day)` 标签写法，但把 8 次的汇总标成 1970-01-01 的日行，还把两个真实日行标成区间行。看板可能没有报错，却把数字放错位置。

当前 SQL 用 `GROUPING SETS` 生成两个粒度，显式打开 `group_by_use_nulls=1`，用日期是否为 NULL 判断区间行。源日期来自非空时间戳，真实日行不会为 NULL。不要删掉这项设置，也不要改成在 BI 外层汇总每日去重人数。22.8 Server 的 HTTP 测试和 26.11.1.1 嵌入式回归均得到上表结果。

```sh
sh labs/clickhouse-visit-pv-uv/verify-server.sh
```

脚本使用 Python 标准库，临时下载并校验官方 22.8.5.29 发行包，只在回环地址起一个短时实例，退出后清理。2026-12-09 在托管 Debian 13 x86_64 / Python 3.12.16 验证。旧版只用于兼容性复现，不是部署建议；未连 Quick BI、真实采集和集群，未验证目标表字段映射、性能或升级。

官方资料：[uniqExact](https://clickhouse.com/docs/sql-reference/aggregate-functions/reference/uniqexact)、[DateTime64](https://clickhouse.com/docs/sql-reference/data-types/datetime64)、[GROUPING](https://clickhouse.com/docs/sql-reference/aggregate-functions/grouping_function)、[chDB 上游](https://github.com/chdb-io/chdb)。 另见 [22.8.5.29 官方发行](https://github.com/ClickHouse/ClickHouse/releases/tag/v22.8.5.29-lts)、[GROUP BY 与汇总空值](https://clickhouse.com/docs/sql-reference/statements/select/group-by)、[HTTP 接口参数](https://clickhouse.com/docs/interfaces/http)。

<a id="function-scope"></a>

### 同名功能只排序，还是合成一个指标？

**解决什么业务问题？** 两个入口都叫「背包」，也可能都有编号 701，但有的 701 表示进入小程序，有的表示首页。同编号连表会把动作绑错，按名称合并也可能改变业务统计。

**建议怎么使用？** 用 [function-report.sql](function-report.sql) 的 `sort` 模式让同名行相邻，保留每行自己的作用域和指标。只有产品和埋点双方确认是同一指标、会员 ID 处于同一账号体系，才给两套原始动作分配同一个稳定 `metric_key`，并切换到 `merge`。不要用展示文字当行标识。

1. 在数据集 SQL 或查询服务加映射。事实至少保留入口、功能号、动作号、事件 ID、事件时间、登录会员 ID。[验证文件](verify_function_scope.py)给出最小建表和样本。没有子动作的来源可用专用值（样本用 0）；有子动作时不能忽略。一个入口若还有多个独立页或版本字典，将它们纳入作用域。映射表按同一复合键登记，给一个指标键维护一个一致显示名（SQL 的 `min(label)` 只是稳定展示，不会判断名字是否应该一致）。
2. 仅复用已经确认含义的指标。查询先筛选北京时间左闭右开区间，折叠内容相同的重投，再按完整作用域关联。没有映射保留「未分类」，同键登记不同目标保留「映射冲突」，两者均按原始键单独显示，不默默丢弃或加入已确认行。不要用 `ANY JOIN` 任挑一条冲突规则。相同事件 ID 跨入口仍不视作同一事件；若同一真实点击被两端重复上报，需额外确认全局稳定的点击 ID 再去重。事件 ID 相同、内容不同的重投冲突仍需入口处理。
3. 服务端只接受 `sort` 与 `merge`，向 SQL 传 `mode`、`start_day`、`end_day`。看板原始行用复合键、合并行用指标键，显示名只用于文字排序。未分类和冲突应可下钻到作用域。同名行未合并时不要把行 UV 加成总人数；合并时 ClickHouse 对原登录会员重新做 `uniqExact`，NULL 和已确认匿名的 0 只贡献点击。

```sh
sh labs/clickhouse-visit-pv-uv/verify-server.sh --function-scope
```

2026-12-12，托管 Debian 13 x86_64 / CPython 3.12.16，实际 ClickHouse Server **22.8.5.29** 回环 HTTP；无 SDK、Docker 或 BI 依赖。合成样本如下（不是线上编号字典）：

| 查询 | 读数 |
| --- | --- |
| 仅排序 | 背包 2 行：「社区」3 次／2 次匿名／1 登录人；「通用」1 次／0 匿名／1 登录人 |
| 确认后合并 | 背包 1 行，4 次／2 次匿名／**1 登录人，不是 2 人**；两个 701 同名仍是不同指标，907/1 还是订单 |
| 错误对照／异常 | 单按功能号关联把 3 次点击连成 6 行；未知入口或动作各保留 1 次；同一原始键两个不同目标时，把对应 3 次单列为冲突，已确认背包只剩 1 次 |

总点击在排序、合并和冲突分流中均为 9。另核对了重复映射不增行、相同原始事件重投不多算、不同入口同事件号及北京时间边界。脚本同时重跑同版原首页例程。未联调 Quick BI、真实动作字典或账号、映射版本切换、采集完整度及生产负载。

官方依据：[ClickHouse JOIN](https://clickhouse.com/docs/sql-reference/statements/select/join)、[uniqExact](https://clickhouse.com/docs/sql-reference/aggregate-functions/reference/uniqexact)、[22.8.5.29 官方发行](https://github.com/ClickHouse/ClickHouse/releases/tag/v22.8.5.29-lts)。

<a id="revision-rollup"></a>

## 已确认埋点有误：修正后旧日或旧页面的 PV/UV 不应残留

**解决什么问题？** 采集端确认一次访问原时间跨错了北京时间零点、一次其实在订单页、一次是无效记录。只是往增量物化视图的来源表追加新版，旧日期或旧页面的 PV、登录用户集合不会自动移除旧贡献。

**怎么使用？** 用不可变事件键和受控的单事件递增版本，保留 append-only 的修正历史。查询先按事件选当前事实，再按更正后的有效性、页面与北京时间范围筛选。登录人数从这次范围的当前事实精确去重，游客只计次数；同一会员在同一天的两次真实访问仍是两次。这里只接受经过确认的采集修正，不因用户后来登录而回写原游客记录。

1. **采集入口：** 真实系统的键可用「来源/租户＋事件 ID」，必须稳定且不能包含可更正的日期、页面或身份。用 UTC 保存发生时间。为同一事件的新版分配严格递增且权威的版本号，相同版本只允许完全相同的规范化载荷。冲突要在入口拒绝或隔离并核对，已入库时可在[刷新前检查完整批次](#revision-conflict)，不能交给 `argMax` 对并列版本随意决定；ClickHouse 表排序键不等于唯一约束。撤销写无效版本，不直接删除旧事实。
2. **报表查询：** [示例 SQL](revision-report.sql) 使用 `argMax(tuple(发生时间, 页面, 登录身份, 有效性), revision)` 取同一版本的完整事实；保留内层空身份，不分列混拼。可在内部先限定不可变的来源/租户，不提前按可能改变的日期、页面或有效性缩小候选。外层才按 `Asia/Shanghai` 半开日期范围和页面筛选，然后算 `count()`、游客 PV、`uniqExact(member_id)`，区间 UV 不加每日值。
3. **纠错与产出：** 有效时间或页面移动时，旧桶和新桶都要重新核对；撤销也要检查旧桶补零（缺数据与真正为零仍要区分）。只追加且不会修正的流可继续使用增量物化视图，需单独处理事件重发。大数据若不能查事件历史，考虑根据旧、新桶从权威事实重建版本化聚合并原子发布；区间 UV 合并正确的状态而非人数。本例没有实现分区重建、版本发布、生产回填或并发采集，避免直接在现网执行切表命令。
4. **排查：** 普通 incremental MV 只处理这次新插入的数据块，不能从历史 UV 集合撤掉一个会员，也不因对目标表执行合并而反算旧贡献。负数只能针对设计成可加减的指标，不是把人数状态做减法的通用办法。

```sh
sh labs/clickhouse-visit-pv-uv/verify-server.sh --revision
```

**2026-12-14 实测**（OpenAI 托管 Debian 13.7 x86_64、CPython 3.12.16、ClickHouse Server 22.8.5.29 本机 HTTP）：[夹具及查询断言](verify_revision.py)。真实 MergeTree 明细和 AggregatingMergeTree 增量物化视图并行验证，使用同一批合成访问。

| 首页结果 | 12 月 8 日 PV / 登录 UV | 12 月 9 日 PV / 登录 UV | 选两日真实 PV / 登录 UV |
| --- | ---: | ---: | ---: |
| 修正前 | 3 / 2 | 2 / 2 | 5 / 3 |
| 更正跨零点、换页面、撤销后，按当前事件重算 | 1 / 0 | 2 / 1 | 3 / 1 |
| 增量状态接到新版与另两条重投，目标表合并后仍错 | 4 / 2 | 4 / 2 | 不是权威结果 |

单独查旧日时，若先按原日期过滤，会复活一条跨日的旧版，得到 2 次而不是 1 次。若先过滤无效和页面，也能复活被撤销或移动的旧版。新版本重发和更晚收到的旧版本都不改变重算结果。未验证同版本冲突入库流程、采集完整性、性能、Quick BI、真实事件迁移或多分片。

[ClickHouse 增量物化视图](https://clickhouse.com/docs/concepts/features/materialized-views/incremental-materialized-view) · [argMax 及并列边界](https://clickhouse.com/docs/sql-reference/aggregate-functions/reference/argmax) · [22.8.5.29 源码](https://github.com/ClickHouse/ClickHouse/tree/v22.8.5.29-lts)。

<a id="revision-conflict"></a>

## 同一事件、同一版本有两份内容，首页 PV 和 UV 还能刷新吗？

**解决什么业务问题？** 补录和重投混在同一批时，一个版本可能同时指向首页和订单页，或既是游客又是登录用户。直接选最大版本无法判断哪份正确，先筛首页还会把另一份藏起来。

**建议怎么使用？** 如果已有可信的版本唯一性保证，可直接用[当前事实重算](#revision-rollup)。来源无法保证时，先固定完整输入，再检查冲突，整批通过才切换结果表。发现冲突时继续展示上次成功批次并标明数据时间。首次就失败则显示待核查，不填 0。代价是多一份输入和候选表，单条歧义也会延迟整个刷新。

### 数据服务接入位置

1. **采集完成后**，批次号标识一份完整输入，事件版本只在同一事件内比较。在 [verify_publication.py](verify_publication.py) 的 `seal` 中用一次 `CREATE TABLE … AS SELECT` 复制明细到独立 MergeTree。后续检查与重算都只读该表。示例用一个写入者保证封存后不改动，未配置只读权限。新到的行留在来源表，下一批再检查。生产需另行确认完整性和截止水位。
2. **筛选前**，运行[同版本冲突检查](revision-conflicts.sql)。按 `event_id, revision` 对时间、页面、规范化身份、有效标志组成的完整元组做 `uniqExact`。只有本来源明确把 NULL 与 0 都定义为游客。事件 ID 在样本内全局唯一，多来源请在检查与[重算 SQL](revision-report.sql)两处都带上来源和租户。禁止先筛日期、页面、有效性或最新版本。本例严格检查全历史，旧版冲突也阻止发布。
3. **生成候选**，`publish` 发现冲突会返回 `blocked` 和事件 ID、版本、变体数。通过后 `build_candidate` 复用原重算 SQL，针对北京时间 12 月 8 至 9 日首页，把日行和区间行写入同一张新表，检查区间行恰好一条。在 Atomic 库内用一次 `EXCHANGE TABLES` 切换 `visit_release.live`。看板用 `current` 的单条查询同时读取批次、日行和区间行，不把多次独立读取视为同一时刻。
4. **恢复**，同一份冲突输入重跑仍会拒发。保留异常记录，向来源核对后用新的更高批次重建完整输入，不能仅补一个更高事件版本或随便删掉一个并列值。未切换的候选表不再追加，重试另建新表。交换响应不明时先查当前批次，已生效就结束，旧批次不回切。切勿直接重复交换，否则可能切回旧表。要求每个批次号只绑定一份已完成的输入且单发布者串行执行，不能防止多个发布者同时抢写。

### 最小运行及结果核对

本机 Docker 使用 Unix socket、Python 3 和已在本地的 `clickhouse/clickhouse-server:22.8` 镜像。运行前确认 Docker 连接到本机。[脚本](verify_docker.py)按现有镜像 ID 创建独立容器，禁用外部网络和端口映射，用容器内原生客户端访问回环地址，数据及日志放在 tmpfs。脚本不拉取镜像，结束时核对容器身份并删除本次实例。

```sh
python3 -B labs/clickhouse-visit-pv-uv/verify_docker.py --publication
```

**2026-12-14 实测**，macOS 26.5 arm64、Docker Desktop 27.3.1、Linux arm64 容器、ClickHouse Server 22.8.21.38、CPython 3.13.7。沿用 [原修正用例](verify_revision.py) 的合成访问。先执行原有修正回归，退出码为 0 并输出以下五项才通过。

```text
PASS batch 1: NULL/0 replay accepted; sealed period PV/UV=3/1
PASS batch 2: early filter found 2/5; blocked twice; active=1
PASS batch 3: newer revision did not mask historical conflicts; active=1
PASS staged but not exchanged: active=1; fresh attempt published batch 4
PASS batch 4: repaired period PV/UV=4/2; retry and stale batch kept active=4
```

- 第 1 批封存后再往来源追加 5 组冲突和新访问 106，第 1 批仍是 3 次访问、1 名登录访客。第 2 批查出 101 页面、102 身份、103 时间、104 撤销标记和 105 历史版本身份的差异。先筛选只能看见 102、105。第 3 批给 102 追加新版，旧冲突仍在。
- 第 4 批以第 1 批和两条指定的权威记录重建。故意留下未切换候选，旧表仍可读。重试切换后两日各 2 次访问、各 1 名登录访客，区间 4 次、游客 1 次、登录访客 2 人。同批重试和过期批次都没有换回旧表。

仅验证单节点固定范围的小表全量刷新。未验证采集端入库拦截、真实权威裁决、进程掉电、跨分片发布、分区增量重建、旧表保留策略、Quick BI 或大表性能。历史 22.8.5.29 的 HTTP 用例与本次容器验证分开记录。

[22.8 并列 argMax 示例](https://github.com/ClickHouse/ClickHouse/blob/v22.8.21.38-lts/docs/en/sql-reference/aggregate-functions/reference/argmax.md) · [uniqExact](https://clickhouse.com/docs/sql-reference/aggregate-functions/reference/uniqexact) · [Atomic 数据库](https://clickhouse.com/docs/engines/database-engines/atomic) · [EXCHANGE TABLES](https://clickhouse.com/docs/sql-reference/statements/exchange) · [返回场景](../../docs/scenarios/visit-pv-uv.md#revision-conflict)

<a id="coverage-gate"></a>

## 看板断了一天，怎样确认能补零？

**解决什么业务问题？** 首页展示连续两天的趋势。第二天最后一条有效访问可能已被撤销，也可能根本没有收到那天的明细。两种情况下 [原查询](revision-report.sql) 都可能缺一行。直接补零会把漏数当成业务下降。

**建议怎么使用？** 对能提供独立完整清单的小批量来源，在切换看板之前调用 [`publish_covered`](verify_coverage.py)。未结算或对账失败时继续读上次发布的 `visit_release.live`，并由调用方提示数据延迟。已由可信来源保证完整且接受稀疏日期的报表可沿用 [`--publication`](#revision-conflict)，省掉一次全量对账。

### 在刷新作业中接入

1. 沿用 [版本明细结构](verify_revision.py) 和 [单发布者的 Atomic 发布表](verify_publication.py)。固定来源、全局唯一事件 ID、页面 `home`、北京时间 2026-12-08 至 09 两天，结束边界是 10 日零点。批号严格递增，事件版本与批号分开。每次重建都封存不可变的完整历史，不能只发增量。
2. 生产者独立给出批次 `N` 的结算凭据 `Receipt(N, ("2026-12-08", "2026-12-09"), 4)` 和同结构清单 `visit_release.expected_N`。示例中的 4 是去除相同重投后的版本条数，含已撤销和移出查询范围的版本。收到的明细另存为 `visit_release.events_N`。即使清单为空也要有明确的零条凭据、两天结算声明及两张空表。示例用合成数据模拟这份上游声明，不能从接收表生成它。
3. 先沿用[同版本冲突检查](revision-conflicts.sql)，再用[双向对账](coverage-check.sql)比较事件、版本、UTC 毫秒时间、页面、身份及有效标记。仅在本例匿名约定下 `NULL` 和 `0` 等价。合并两侧后按完整内容分组，检查清单条数和两侧独有的条数。例如漏了撤销却多了一条订单页访问，虽各有 4 个版本，仍会得到 `missing=1, extra=1`。
4. 核对通过后，先按事件取最新版，再筛页面、日期和有效性。只在候选表给缺失的日行补 0。核对每天恰有一行、区间恰有一行、各日 PV 和游客 PV 分别加总等于区间值。区间登录 UV 从明细重算。最后执行一次 `EXCHANGE TABLES`。每次读报表应使用同一批次，跨多次读取时需核对批号。
5. 同版冲突返回 `blocked`，凭据或差集异常抛出 `Incomplete`。两者都在切换前结束。丢失输入时回查来源，用更高批号重新封存。若切换响应丢失，先读线上表的批号，同批已生效或批号更旧时跳过。不要直接交换旧候选表。不同发布者同时写、输出跨分片、清单本身失真和来源与接收端同时漏数均不在保证范围内。

### 运行与验收

本机 Docker Unix socket、已有 `clickhouse/clickhouse-server:22.8` 镜像和 Python 3.9+ 即可。在仓库根目录执行下列命令。[运行器](verify_docker.py)使用镜像 ID、独立容器、禁用外部网络、无端口映射、数据和日志用 tmpfs。结果从真实表读取并断言，成功时退出码为 0，结束前删除测试容器。

```sh
python3 -B labs/clickhouse-visit-pv-uv/verify_docker.py --coverage
```

**2026-12-15 实测**，macOS 26.5 arm64、CPython 3.13.7、Docker Desktop 27.3.1、Linux arm64 容器、ClickHouse Server 22.8.21.38。以下批号属于本例，独立于前一节。

```text
PASS empty: no/wrong/partial receipt or short manifest blocked; closed zero -> 2 days + period
PASS replay: NULL/0 counted once; daily UV=1+1, period PV/guest/UV=3/1/1
PASS missing day, swapped withdrawal, changed payload and conflict all keep live=2
PASS repaired: live=7 day 2 zero, period PV/guest/UV=2/1/1; retry and stale safe
PASS 6 missing versions keep live=7; all 3 visits withdrawn with full history -> live=9 all zero
```

| 批次 | 核对点 | 应读到的结果 |
| --- | --- | --- |
| 1 | 无凭据、批号错误、少一天或清单条数不足，随后明确结算为零 | 先无发布行，确认后两条日行和一条区间行全为零 |
| 2 | 一位会员跨天访问，另有一次游客访问及重投 | 两天登录 UV 各 1，区间登录 UV 仍为 1 |
| 3–6 | 少一天、等量替换撤销且重试、同键有效标记被改、同版身份冲突 | 都保留第 2 批的 3 PV、1 游客 PV、1 登录 UV |
| 7 | 补全撤销，再重试本批和旧批 | 第二天为零，区间 2 PV、1 游客 PV、1 登录 UV |
| 8–9 | 同一份六版本清单，先漏掉全部版本，再收到完整的三次访问与三次撤销 | 原始区间查询都为零。第 8 批被拒，第 9 批发布全零 |

这里只验证单节点对账、重算和发布。未实测上游结算与回执传输、生产采集、BI 页面、并发发布或大批量成本。

[22.8 UNION ALL](https://github.com/ClickHouse/ClickHouse/blob/v22.8.21.38-lts/docs/en/sql-reference/statements/select/union.md) · [分组与 NULL](https://github.com/ClickHouse/ClickHouse/blob/v22.8.21.38-lts/docs/en/sql-reference/statements/select/group-by.md) · [条件聚合示例](https://github.com/ClickHouse/ClickHouse/blob/v22.8.21.38-lts/docs/en/sql-reference/aggregate-functions/combinators.md) · [原子切换](https://clickhouse.com/docs/sql-reference/statements/exchange) · [返回看板场景](../../docs/scenarios/visit-pv-uv.md#coverage-gate)

<a id="uv-bucket-rebuild"></a>

## 一天的登录人数没变，两天合计却变了

**解决什么问题？** 首页第 1 天原来是 A、B，第 2 天是 A。纠错把第 1 天的 A 改成 C。每天仍是 2 人和 1 人，但两天去重从 2 变 3。按每日总数判断「无变化」会让顶部卡片过时；只合并新成员 C 会留下旧成员 A，把第 1 天误报成 3 人。

**怎么接？** 埋点明细以稳定事件 ID、权威版本、日期和页面为准。修正不是网络重投，也不是给历史游客补挂身份。先满足[同版本不冲突](#revision-conflict)和[来源完整性](#coverage-gate)，再按批号发布：

1. 从变更事件在旧、新版本的有效事实获取两侧的「日期 × 页面」桶；来源跨渠道时把渠道也纳入作用域，双方都标记。即使桶里最后一条记录移走，旧桶也不能沿用。日期在采集时按明确 UTC/北京时间协议计算，本例用已分好的日期。
2. 已有 ClickHouse 聚合表时，从权威明细重算这些桶的 `uniqExactState`，未受影响的状态复制到候选版，不给旧状态追加补丁。撤掉 B 的一条访问时，B 若还有一条有效访问，就应保留在新状态里。真实数据须确认匿名标记，本例 0 不计登录 UV。
3. 一起校验后切换整张候选表。[读取 SQL](uv-state-report.sql) 一次扫描，用 `uniqExactMerge` 同时拿每日及区间两种结果，不加日标量。示例是单节点单发布者的 `EXCHANGE TABLES`；两个独立看板查询不能只靠切表避免跨请求混版，需要绑定同一不可变发布版本。多个发布者需要独立协调。没有日桶时先验证采集覆盖再补零。

明细重扫能满足查询成本时，优先保留[从权威事实直接重算](#revision-rollup)，更简单。仅在需要复用大量桶状态时再考虑受影响桶复用。本夹具只有受影响的聚合状态重算；权威事实仍按全输入扫描，没有声称分区扫描量或持久化成本下降。精确集合越大，状态可能越大，生产需实际压测。

Linux x86_64 非 root、Python 3、curl、tar 和 sha512sum。在仓库根目录运行：

```sh
sh labs/clickhouse-visit-pv-uv/verify-server.sh --uv-state
```

2026-12-15，OpenAI 托管 Debian 13.7，CPython 3.12.16，ClickHouse Server 22.8.5.29。下载官方固定包、校验，启动回环实例。验证：

| 首页读法 | 第一天 | 第二天 | 两天精确去重 |
| --- | ---: | ---: | ---: |
| 原发布或仅比较日人数后跳过重建 | 2 | 1 | 2 |
| 在旧状态上追加修正后成员 | 3 | 1 | 3 |
| 重建受影响桶后发布 | 2 | 1 | 3 |

真实合成更正包含：撤销 A、为同日新增 C、撤掉 B 两条中的一条、把一个访问从购物车次日移至详情页第三日。第二天首页状态沿用；购物车旧桶移除，详情页新桶出现。候选完成但未切换仍读取旧版；切换后两种首页读数与明细直算一致，旧表仍能独立读取。仅合成权威输入和登录 UV；未测试 Quick BI 接入、PV 修正、来源清单、多发布者、分布式或实际规模。

官方文档：[增量物化视图](https://clickhouse.com/docs/concepts/features/materialized-views/incremental-materialized-view) · [uniqExact](https://clickhouse.com/docs/sql-reference/aggregate-functions/reference/uniqexact) · [聚合函数组合器](https://clickhouse.com/docs/sql-reference/aggregate-functions/combinators)。

<a id="screen-depth"></a>

## 首页滑屏：第 7 屏的「7」不是 7 个人

**解决什么？** 一位用户报告第 6、7 屏，另一位只报告第 7 屏。第 7 屏有两位登录会员，不能因为两人都填 7 就去掉一位；第二位达到第 7 屏也不能反推确实曝光了第 6 屏。

**怎么用？** 先展示「第几屏有记录／登录去重人数」。需要看深度阈值时新增「最深上报达到第 N 屏／登录去重人数」；两个指标不可混称为曝光或漏斗。第 N 屏是整数维度，按数值排序，不是事件 ID。

1. 核对埋点契约后，导入稳定的接收回执号、登录会员 ID、上报深度、功能码、页面及 UTC 时间。若确认实际表里 `event_id` 是深度，用独立的受信原事件身份防重；不要凭字段名猜含义。两个用户的深度相同仍是独立记录。回执同号且内容相同只保留一份；同号异内容应在接入端阻断、对账，不能用本例的 `DISTINCT` 当冲突裁决。
2. 示例只纳入首页 1009，排除 1013 与其它页面；深度必须是合法整数并在已知屏数上限内。按用户选择的半开时间区间绑定 UTC 端点。把深度解析成整数后再分组和排序，避免字符排序或溢出值误归组。屏数应由应用正整数校验并限幅，不接受任意大参数。
3. 每屏直接按会员去重；匿名只计去掉同回执重放后的次数。达到阈值是「先求每个登录会员最高上报，再比较 N」，没有匿名人数。区间不等于一次会话，逐屏人数不可相加为总人数。例程阈值用小范围交叉计算，不作为大看板容量方案；无观测行也不证明埋点链路完整。

从根目录执行 `sh labs/clickhouse-visit-pv-uv/verify-server.sh --screen-depth`。Linux x86_64、Python 3、curl、tar、sha512sum，无需 Docker 或 BI 账户；运行隔离回环 ClickHouse Server 22.8.5.29。[参数化 SQL](screen_depth.sql) · [测试数据及断言](verify_screen_depth.py)。入参分别是页面、UTC 起止时间、有效屏数上限。

2026-12-15 OpenAI 托管 Debian 13 x86_64、Python 3.12.16 通过：有记录人数第 6 屏 1、第 7 屏 2；最深上报达到两个阈值均为 2。第 7 屏匿名次数 2，重复回执不扩计，按深度去重的错误对照仅 1 个会员。1013、其它页面、非法深度和结束端点都排除；空区间阈值为 0。未连接 Quick BI、生产埋点 SDK、事件冲突处理、真实页面曝光或大规模数据。[ClickHouse uniqExact](https://clickhouse.com/docs/sql-reference/aggregate-functions/reference/uniqexact) · [官方 22.8.5.29 LTS 源码](https://github.com/ClickHouse/ClickHouse/tree/v22.8.5.29-lts)。

<a id="mysql-source-seal"></a>

## MySQL 采集侧独立封账，ClickHouse 看板不要拿收到的数据自证完整

**解决什么问题？** 首页第二天某次访问被撤销，但分析库漏收撤销，另收一条订单页事件，明细总数仍是 4。直接刷新会保留错误的首页 PV 与登录 UV。

**怎么用？** 采集库在有权声明日期结清的地方，以同一 InnoDB 事务保留版本清单、闭合日期和批次头。ClickHouse 刷新作业分别读取已提交的封账快照与接收到的明细。先对全量规范化版本做双向差集，再按最新版本筛页面、聚合和补零；检查通过才切换 Atomic 数据库中的日行和区间行。一条撤销或一条移出首页的记录也要对账，不能预先过滤。差异批次保持旧版并告警，查明缺失后使用更高批号重试。源仍在追加时切记锁定输入批次，不从两端各选“最新”。

1. 按 [MySQL 表结构](upstream-seal.sql)记录源事件及按版本保留的封账内容。例程只有一个生产者，所有封账读发生在同一事务，提交过的批号及明细不再改写；线上需要写入权限保证、真正可信的关闭日期和多写者的截止位置。这里的源是隔离 MySQL 里的合成事件，不是线上采集证明。
2. 在刷新作业接 [Python 取清单、落批次及验收](verify_upstream.py)。PyMySQL 读取源清单，ClickHouse HTTP 用 `JSONEachRow` 写预期表与接收表；后者在例程由单独的合成交付路径提供。生产可用文件、消息或 CDC 传明细，但需独立保存核验来源，不能用未验证的同一份下游明细派生两张表。
3. 用[双向差集 SQL](coverage-check.sql)对齐事件 ID、版本、时间、页面、身份与是否撤销，再用已验证的仓库单发布者切换。若两个通道都漏掉，且源本身错称完整，这一门禁仍不能证明真实到访完整。数据量大时另设计有界批次和保留策略。

```sh
sh labs/clickhouse-visit-pv-uv/verify-upstream.sh
```

需要非 root 的 Linux x86_64、Python 3 / pip、curl、dpkg-deb。固定发行包临时下载，不需 Docker。[运行入口](verify-upstream.sh) · [官方 MySQL COMMIT](https://dev.mysql.com/doc/refman/8.0/en/commit.html) · [ClickHouse EXCHANGE](https://clickhouse.com/docs/sql-reference/statements/exchange) · [JSONEachRow](https://clickhouse.com/docs/interfaces/formats/JSONEachRow)。

2026-12-16，北京时间，OpenAI 托管 Debian 13，CPython 3.12.16，PyMySQL 1.1.2，MySQL 8.0.46 InnoDB（回环 TLS）＋ ClickHouse Server 22.8.5.29（回环 HTTP）。未提交封账在另一连接不可见。错误批次清单和接收都是 4 条，漏撤销、多一条订单页事件，保持首页区间 3 PV/2 UV。正确新批次即使重投一条也发布为 2 PV/1 UV，第二天可信为 0；旧批及同批重放不切回。不涉及真实采集、CDC、多发布者、生产 BI 或多分片。
