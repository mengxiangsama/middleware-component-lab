# DuckDB 用分端访问文件核算注册留存

**解决什么业务问题？** 11 月 9 日注册的会员在 12 月 9 日用 App 回来过，网页明细还没到。此时展示最终 D30 会把半批当成全天。两端都到后，如果同一个人又在网页访问，分别去重再相加还会多算一人。

**建议怎么使用？** 只有端内账号时，归属稳定看[按来源映射会员](#account-map)，会换绑看[访问当时的归属](#visit-time-owner)。两端可以按相同业务日交付封存的 Parquet 全量文件，且会员键已打通时，在导出与报表之间加一道本地核对。先确认指定版本下当天 App 和网页都已交付，再按会员计算精确第 N 天的回访。若访问事实和完成标记已经在同一 MySQL 库，优先沿用[同库查询](../mysql-cohort-retention/README.md)，省去文件交接和本地副本。若来源会变，先看[小程序上线与网页停采](#source-calendar)。见[留存场景选型](../../docs/scenarios/signup-cohort-retention.md#two-source-retention)。

## 从仓库根目录复现

需要 Python 3.11 以上、pip、兼容的 DuckDB 1.4.4 wheel 和下载网络。换绑测试另需本地 IANA 时区数据（Asia/Shanghai）。以下命令把依赖装进临时目录，用合成会员生成真实 Parquet 文件，写入本地 DuckDB 文件并重新打开核对，无需数据库服务。

```sh
sh labs/duckdb-cohort-retention/verify.sh
```

[运行入口](verify.sh)和[验收脚本](verify.py)退出后清理临时文件。退出码为 0 时，对照[两端交付](#evidence)、[同日多次发布](#published-retention)、[来源切换](#source-calendar)、[注册快照换版](#signup-version)、[跨端账号归属](#account-map)和[当日换绑](#visit-time-owner)的实测输出。

## 在导入任务与报表中接入

1. 在独立的新库执行 [schema.sql](schema.sql)。向 `signup(member_id, signup_day)` 装入已结算的注册快照，每会员一行。所有日期按北京时间预先归一。两端使用相同、非空的会员文本键，保留前导零。访客不参与会员留存，身份合并和时区转换由上游完成。
2. 每个版本、观察日和来源各交一份完整文件，来源固定为 `app`、`web`。文件按顺序含 `edition INTEGER, visit_day DATE, origin VARCHAR, member_id VARCHAR`。上游另交可信的 [Manifest](load.py)，依次为版本号、观察日、来源、原始行数、文件字节的 SHA-256 小写十六进制摘要、封存日。封存日必须晚于观察日，且不晚于接收方的业务日。空批也要交同结构零行文件和清单。空文件没有明细可核验归属，依赖清单绑定日期、版本及来源。不能在接收端拿到文件后自行生成预期值。
3. 单进程、专用空闲写连接调用 `load_batch(db, manifest, path, received_on=收件日)`。从受控本地目录复制文件，校验和读取同一私有副本。DuckDB 在一笔事务内登记回执、检查列和行数、逐行核对分区键并写明细，失败撤销整批。接收日从本地可信作业记录取得。保留输入到提交确认。
4. 读取端调用 [report](load.py)，依次传连接、版本号、注册起日、注册止日（不含）、报表业务日和 N。支持 1、3、7、14、30。[report.sql](report.sql) 先按版本和接收日期检查两端回执，再对该版本按日、会员去重。注册日加 N 是唯一目标日，D29 缺数不阻塞 D30。注册月份不裁掉次月访问。
5. 按 `status` 展示。目标日未结束为 `NOT_DUE`，缺交为 `MISSING_APP`、`MISSING_WEB` 或 `MISSING_BOTH`，这些行的已观察分母、回访数和百分比都为 NULL。仅 `READY` 的注册队列可显示 0%。`TOTAL` 的分母是已观察队列的注册人数之和，用它除以所选注册人数即可展示覆盖比例。全无完整队列时百分比为空，无注册时无行。

### 观察一次补齐

在本例目录、已有 `duckdb==1.4.4` 的 Python 环境中执行以下片段。实验生成器代替交付方，实际导入时换成上游清单和文件。

```python
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
import duckdb
from load import HERE, load_batch, report
from verify import export  # 只用来生成实验文件及其独立清单

today = date(2026, 12, 10)
period = (date(2026, 11, 1), date(2026, 12, 1), today)
with TemporaryDirectory() as tmp, duckdb.connect() as db:
    db.execute((HERE / "schema.sql").read_text())
    db.execute("INSERT INTO signup VALUES ('001', '2026-11-09')")
    for source in ("app", "web"):
        manifest, path = export(db, Path(tmp), date(2026, 12, 9), source, ["001"])
        load_batch(db, manifest, path, received_on=today)
        print(report(db, 1, *period, n=30)[0][2:])
```

第一次输出 `('MISSING_WEB', 1, None, None, None)`，第二次输出 `('READY', 1, 1, 1, 100.0)`。两端同一会员只计一次。

## 失败与恢复

- 缺文件先保留待统计。若清单或内容有误，保留异常文件供核对，重新取得可信交付后重试。不要手写完成标记。数据库只接收合格的交付，没有实现异常文件归档。
- 同一版本、日、来源只有一张回执。相同清单与文件重试返回 `REPLAY`，内容、行数或封存日冲突会被拒绝。更正要另开版本并交齐所需日期的两端文件，查询显式选版，不能把两个版本各取一端。文件重新编码即使业务行相同，也可能产生不同摘要。
- 旧读事务仍见补交前的快照，结束后再查。这里验证了同一进程内的独立读写连接。按接收日限制可见范围只精确到日。同日补交会改变同一版查询，不能据此复原当天某一分钟发布过的报表。需要核对已经发出的报表时，按[发布号保存结果和清单](#published-retention)。
- 上述默认收件示例固定两端、一个导入写入者，文件副本和暂存表需要额外空间。没有验证多进程竞争写入、大文件负载、原始埋点无漏报、身份映射、真实采集或 Quick BI。若某端当天停采，需先明确业务规则，不能把缺报当空批。

<a id="evidence"></a>

## 2026-12-16 本机实测

macOS 26.5 arm64、CPython 3.13.7、DuckDB 1.4.4。报表业务日取 2026-12-10，选择 11 月注册的 8 人。复用原 MySQL 示例的日期与人数，单独验证文件交付。两套数据库没有联合运行。

| 注册日 | D30 观察日 | 注册人数 | 第 1 版的交付与结果 |
| --- | --- | ---: | --- |
| 11 月 7 日 | 12 月 7 日 | 2 | A 在 App 两次、网页一次，合计 1/2。分端去重再加会错成 2/2。 |
| 11 月 8 日 | 12 月 8 日 | 1 | 两端均交零行文件，0/1。C 前一天的访问不算。 |
| 11 月 9 日 | 12 月 9 日 | 1 | App 有 D，网页仅第 2 版到达，仍待统计。第 1 版网页补到后为 1/1。 |
| 11 月 10、11 日 | 12 月 10、11 日 | 3、1 | 当天和未来均待统计。10 日提前封空被拒，11 日收齐两个封存批次后，10 日回访为 1/3。 |

```text
unsafe: Dec 7 counts 2 for one person; Dec 9 sees 1 despite missing web
D30: cross-device=1/2 sealed-empty=0/1 missing-web=NULL today/future=NULL
before: retained=1 observed=3 selected=8 pct=33.33
rejected: missing file, schema, bytes, count, day, source, edition, null member
after: old snapshot=1/3 fresh=2/4 pct=50.00 replay=unchanged conflict=rejected
rollover: early empty rejected, next day missing until final pair, then 1/3
PASS DuckDB 1.4.4 reopen=2/4 edition 1 web rows on Dec 9=1
PASS files=48 reports=60 cells=180 totals=60 ready/pending=[1, 3, 7, 14, 30]
```

补齐前覆盖 3/8 人，回访率 1/3。补齐后覆盖 4/8 人，回访率 2/4。实测坏批次不留网页回执或半批明细，关闭重开文件库后结果一致。另核对 D1 全部缺交、无注册、错版隔离和接收日前的结果。

[五窗口复算](verify_windows.py)独立使用生产端合成的会员集合计算期望结果。两版、六个报表日期和五个窗口共 60 份报告，每个窗口均含已观察和待统计。逐一对比 180 个队列单元和 60 个汇总，包含 `001` 与 `1`、`X` 与 `x` 等不同会员。

[DuckDB 1.4.4](https://github.com/duckdb/duckdb/releases/tag/v1.4.4) · [Parquet 读写](https://duckdb.org/docs/1.4/data/parquet/overview.html) · [官方 COPY 参数示例](https://github.com/duckdb/duckdb/blob/v1.4.4/test/sql/copy/parquet/copy_option_prepared.test) · [聚合去重](https://duckdb.org/docs/1.4/sql/functions/aggregates.html) · [事务](https://duckdb.org/docs/1.4/sql/statements/transactions.html) · [并发范围](https://duckdb.org/docs/1.4/connect/concurrency.html)

<a id="published-retention"></a>

## 同一天补交网页文件，早报和晚报为什么不一样？

**解决什么业务问题？** 早报选中 8 名注册会员，完整队列只有 3 人，其中 1 人回访。网页文件下午补齐，重跑同一版 D30 变成 4 人中 2 人回访。业务日、文件版号都没变，只记这两个值不能还原早报。

**建议怎么使用？** 只看最新进度时继续用 [report](load.py)。需要解释已经发出的数字时，在报表任务把数字交给展示层之前，为每一次正式发布分配稳定的发布号。把发布号也写在报表上。每次多存一份小型矩阵和来源清单，仍共用原始访问数据。适合单进程本地库、注册快照固定、两端按日交文件的报表。

### 接入与核对

1. 沿用上面的依赖、[基础表](schema.sql)和收件流程。在该库一次性执行 [publication.sql](publication.sql)。同一库只使用一份已确认的注册快照。每期发布号全库唯一，由调用方持久保存。
2. 在空闲连接调用 [publish](publication.py)。它在一个 DuckDB 事务中登记参数、执行[原查询](report.sql)、保存各注册日及汇总行，再复制同版、目标日匹配且报表日以前或当天收到的文件回执。清单保留来源、行数、摘要、封存日和收件日，包含已交的空批和只到一端的回执，不复制会员明细。报表行按位置保存，汇总行无注册日也能保留。
3. 提交成功后向下游提供发布号。查历史只调用 `read_release`。返回值依次为参数、报表行和输入清单。无注册时有发布记录但后两项为空，未知发布号抛出 `KeyError`。不能静默回退到最新查询。

下面的片段在本例目录、已安装 DuckDB 1.4.4 的环境运行。用两个真实 Parquet 文件演示一次补交。正式任务替换合成数据和发布号。

```python
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
import duckdb
from load import HERE, load_batch
from publication import publish, read_release
from verify import export

params = (1, date(2026, 11, 1), date(2026, 12, 1), date(2026, 12, 10), 30)
with TemporaryDirectory() as tmp, duckdb.connect(str(Path(tmp) / "demo.duckdb")) as db:
    for schema in ("schema.sql", "publication.sql"):
        db.execute((HERE / schema).read_text())
    db.execute("INSERT INTO signup VALUES ('001', '2026-11-09')")
    for source, key in (("app", "am"), ("web", "pm")):
        batch = export(db, Path(tmp), date(2026, 12, 9), source, ["001"])
        load_batch(db, *batch, received_on=params[3])
        publish(db, key, *params)
    for key in ("am", "pm"):
        saved = read_release(db, key)
        print(key, saved.cells[0][2:], len(saved.inputs))
```

输出中最后一列为回执数。早报读取时两份文件都已到库，仍显示网页缺交。

```text
am ('MISSING_WEB', 1, None, None, None) 1
pm ('READY', 1, 1, 1, 100.0) 2
```

### 重试与恢复

- **同号重试**　复用原版号、注册起止、报表日和 N，读取首次提交的结果。换参数会拒绝。确认要纳入新补交时另开发布号。文件版号描述数据修订，发布号标识某次报表，两者分别保存。
- **进程中断**　丢响应时保留数据库及其 WAL，关闭故障连接，以可写方式重开并查原号。已提交就交付原结果。查无记录且确认原任务已退出时才重新发布。重新计算可能看到后来补交的数据，因此必须在提交后才对外展示。数据库打不开时先排障，不能当作没有记录。
- **同号竞争**　推荐串行发布。同一进程两个独立连接竞争时，唯一约束可能在写清单或提交时拒绝一方。失败方结束本次事务，换新连接核对原号和参数。参数不一致就停止并核查。其余错误不能一律当成重复成功。
- **边界**　仅按已有发布号回看，不能还原从未保存的任意时刻。原始文件和可信清单仍由上游归档。示例只追加，未防止直接改表，也没验证注册快照变更、跨进程并发写、磁盘掉电、恢复旧备份、报表送达或真实 BI。

### 2026-12-17 本机验证

macOS 26.5 arm64、CPython 3.13.7、DuckDB 1.4.4。仓库根运行下列命令，退出码须为 0。前两个测试保留原有的导入和窗口回归，[五窗口校验](verify_windows.py)另外用生产端合成清单和会员集合逐项比对两版、六个报表日、五个窗口的 60 份发布参数、180 个队列单元、60 个汇总与全部可见文件回执。

```sh
sh labs/duckdb-cohort-retention/verify.sh
```

[同日补交实验](verify_publication.py)用 8 人队列。12 月 8 日两端均交空批，0/1 不变。12 月 9 日缺网页时，早报汇总 1/3（33.33%）。补到后晚报 2/4（50%）。发布中用第二连接提交网页文件，首个事务仍保存 5 张回执，其他连接读不到半份报告。另用子进程分别在写完报表行但尚未复制清单、提交后尚未回传结果时退出，重开文件库核对。下方为本次新增输出。

```text
PASS archived reports=60 cells, totals and visible receipt lists match
PASS exit before commit: header/cells/inputs=0/0/0; same id retry=1/3
PASS web committed between writes: partial release hidden; snapshot=1/3 inputs=5
PASS lost reply: morning replay=1/3 inputs=5; live and evening=2/4 inputs=6
PASS Dec 8 sealed zero=0/1; Dec 9 MISSING_WEB -> 1/1; other edition/day excluded
PASS changed parameters rejected; no signups saved as empty; unknown id absent
PASS same id conflicts at file insert and header commit; different request stays rejected
PASS DuckDB 1.4.4 competing publishers: one commit; reopen matches all releases
```

[DuckDB 事务与快照隔离](https://duckdb.org/docs/1.4/sql/statements/transactions.html) · [并发写入范围](https://duckdb.org/docs/1.4/connect/concurrency.html) · [主键约束](https://duckdb.org/docs/1.4/sql/constraints.html) · [数据库文件与 WAL](https://duckdb.org/docs/1.4/operations_manual/footprint_of_duckdb/files_created_by_duckdb.html)

<a id="source-calendar"></a>

## 小程序刚上线，网页又停采，按哪一天的来源算回访？

**解决什么业务问题？** 12 月 8 日小程序开始上报，12 月 9 日网页正式停采。若沿用固定两端，8 日可能提前出数，9 日又会等一个不再交付的来源。即使交付份数凑够，停采端的残留明细也可能污染分子。

**建议怎么使用？** 在计算前确认各端在北京时间哪些自然日应采集。按注册日加 N 得到目标日，只认该日应交、同版、报表日已可见的文件。两端不变就直接用[固定交付](#evidence)。若现成的同库完成标记已涵盖所有当日来源，可沿用 [MySQL 示例](../mysql-cohort-retention/README.md)。临时采集故障不等于业务停采，缺文件时继续等待。

### 接入步骤

1. 在空闲连接上对**新空库**调用 [initialize_calendar](load.py)，不要先手工建表。函数在同一事务创建[基础表](schema.sql)并设置 `source_span`。来源可选 `app`、`web`、`mini`，每行依次为来源、首日和首个停采日。相邻两段可以首尾相接，同端重叠会失败。直接执行基础表脚本仍默认要求 App 和网页。
2. 装入固定注册快照。用 [load_batch](load.py) 导入每端每日的完整 Parquet 与独立可信清单。按文件的访问日核验来源，晚到仍保留实际收件日。停采期的空批也拒收。同版同日同端重交不增行，冲突退回核查，修订另开文件版本。
3. [report.sql](report.sql) 逐个目标日生成应交集合，按名称查缺，再用有效回执筛明细，按日和会员去重。沿用原七列。目标日未结束优先 `NOT_DUE`，到期却无来源返回 `NO_PLAN`。缺交列出来源，如 `MISSING_APP_MINI`。仅 App 与网页应交且全缺时保留 `MISSING_BOTH`。这些状态下分母、回访数和比例均为空。
4. 需留证时再执行一次 [publication.sql](publication.sql)。[发布事务](publication.py)通过同一有效回执视图记录实际输入，包括未齐队列已交的部分。新文件提交后可以新号发布，查旧号用 `read_release`。同一库的所有版本共用固定排期，另存该库与排期依据。改排期要用新库重建，保留原库，不能靠切换文件版号修改已发布的规则。

### 最小复现

在本例目录使用 Python 3.11+ 和 `duckdb==1.4.4`。片段用[实验导出器](verify.py)代替上游。实际接入时由采集方提供文件与原始清单。

```python
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
import duckdb
from load import initialize_calendar, load_batch, report
from verify import export

day = date(2026, 12, 8)
today = date(2026, 12, 12)
with TemporaryDirectory() as tmp, duckdb.connect(str(Path(tmp) / "cohorts.duckdb")) as db:
    initialize_calendar(db, [
        ("app", date(2026, 12, 7), date(2026, 12, 10)),
        ("web", date(2026, 12, 7), date(2026, 12, 9)),
        ("mini", day, date(2026, 12, 11)),
    ])
    db.execute("INSERT INTO signup VALUES ('C', '2026-11-08'), ('D', '2026-11-08'), ('E', '2026-11-08')")
    for origin, members in [("app", ["C"]), ("web", ["C"]), ("mini", ["C", "D", "D"])]:
        batch = export(db, Path(tmp), day, origin, members)
        load_batch(db, *batch, received_on=today)
        print(report(db, 1, date(2026, 11, 1), date(2026, 12, 1), today, n=30)[0][2:])
```

依次缺两端、缺小程序、三端到齐。C 在三端都有访问，D 在小程序重复，两人各计一次。

```text
('MISSING_MINI_WEB', 3, None, None, None)
('MISSING_MINI', 3, None, None, None)
('READY', 3, 3, 2, 66.67)
```

### 2026-12-17 联调证据

macOS 26.5 arm64、CPython 3.13.7、DuckDB 1.4.4 文件库与本地 Parquet。仓库根运行 [verify.sh](verify.sh)，需要 pip 及匹配的 wheel。脚本使用临时目录，退出码应为 0。

```sh
sh labs/duckdb-cohort-retention/verify.sh
```

[切换验收](verify_calendar.py)把观察日固定在 12 月 7 至 12 日，按各个 N 倒推注册日期。使用 10 名合成会员，每次独立建库，报表业务日为 12 月 12 日。

| 观察日 | 应交端 | 验收 |
| --- | --- | --- |
| 7 日 | App、网页 | 12 日才收到的停采前网页文件仍有效，跨端合计 1/2 |
| 8 日 | App、网页、小程序 | 其他版小程序文件不能填缺。同版补齐后由待统计变为 2/3 |
| 9 日 | App、小程序 | 故意绕过导入接口写入一张过期网页回执与访问。不能顶替小程序，补齐后按 1/2 统计，发布清单不含网页 |
| 10 日 | 小程序 | 只有一端应交，已封存零行文件，结果为 0/1 |
| 11 日 | 无排期 | `NO_PLAN`，核查排期，不能填零 |
| 12 日 | 无排期且尚未结束 | `NOT_DUE`，不纳入分母 |

早报写完报表行后，第二个连接补交 8 日小程序文件，再由早报事务复制清单。早报只覆盖 5 人，回访 2 人，7 张回执。晚报覆盖 8 人，回访 4 人，8 张回执。原号重试与重开文件后早报都保持原值。关键输出如下。

```text
PASS invalid spans rejected, overlap rolled back all tables, adjacent spans accepted
PASS early mini / retired web / inactive app / uncovered day: no receipts
PASS stale web sees 2/2 without filtering, scheduled=1/2; mini only=0/1
PASS missing mini blocks Dec 8; Dec 11 NO_PLAN and Dec 12 NOT_DUE excluded
PASS same-day arrival: morning=2/5 files=7, evening=4/8 files=8, selected=10
PASS Dec 8 app+web+mini unique=2/3; replay stable, changed file rejected
PASS live reinitialization rejected; both releases and current matrix survive reopen
PASS source changes verified at D1, D3, D7, D14, D30
PASS temporary DuckDB and Parquet files removed
```

边界为单进程内独立连接、按自然日切换和已统一的会员标识。不能据此证明源数据齐全，也未实测盘中切换、跨端身份推断、旧库迁移、直接改表防护或真实 BI 交付。

[DuckDB 1.4.4](https://github.com/duckdb/duckdb/releases/tag/v1.4.4) · [Parquet 读写](https://duckdb.org/docs/1.4/data/parquet/overview.html) · [有序聚合](https://duckdb.org/docs/1.4/sql/functions/aggregates.html) · [事务](https://duckdb.org/docs/1.4/sql/statements/transactions.html) · [返回留存场景](../../docs/scenarios/signup-cohort-retention.md#source-calendar)

<a id="signup-version"></a>
## 上游修正注册日后，如何复核已发出的留存？

**解决什么业务问题？** 每日新增人数没变，回访文件也没换，修正了会员所属的注册日却可能改变每个人的 D30。需要区分名单更正与同日补交，并能查回更正前的分母。

**建议怎么使用？** 能交付可信的注册全量时，保存每版名单，发布时明确选版。只用固定名单的项目沿用原调用即可。若只有端内号且有可信对照表，见[按来源映射会员](#account-map)。手里只有增量时，先在上游重建全量。见[选型与反例](../../docs/scenarios/signup-cohort-retention.md#signup-version)。

### 接在注册导出和报表发布之间

1. 复用 [load.py](load.py) 初始化新文件库及来源排期，再执行一次 [publication.sql](publication.sql)。每个版本多存一份名单。旧库仍可用固定名单模式，不能直接重跑建表脚本升级。
2. 用 [load_signups](snapshots.py) 核验一份封存的 Parquet。列顺序为 `signup_version INTEGER, member_id VARCHAR, signup_day DATE`，每版每人一行，保留前导零。清单独立给出完整区间（左闭右开）、行数、SHA-256 与封存日。零行也要有清单和文件。测试在本地生成两者，生产中要验证清单来源。
3. 访问侧仍用 `load_batch`。在空闲连接中按下例调用，`digest` 和 `path` 分别来自清单和收件目录。完整可运行数据见 [verify_snapshots.py](verify_snapshots.py)。

```python
from datetime import date
from snapshots import SignupManifest, load_signups
from publication import publish, read_release

start, end, today = date(2026, 11, 7), date(2026, 11, 10), date(2026, 12, 12)
m = SignupManifest(10, start, end, 2, digest, date(2026, 12, 11))
load_signups(db, m, path, received_on=today)
publish(db, "old-full", 1, start, end, today, 30, signup_version=10)
old = read_release(db, "old-full")
assert publish(db, "old-full", *old.parameters) == old
```

访问版本 1 与注册版本 10 各自独立。用指定版的会员集合限定 [report.sql](report.sql)，按调整后的目标日取所需来源。[发布](publication.py)在同一事务内保存结果及文件清单。同版本同清单重交不修改首次接收日，冲突拒收。缺版、收件晚于报表日、覆盖区间不足或库内名单少行时停止新发布。先核对原始文件和库的完整性，缺损时从可信备份恢复或封存新版。不要直接篡改已发快照。

并发抢同一发布号时，失败方重连后查原号并比较所有参数。固定模式五项，换版模式另含注册版本。提交前退出且查无记录时用原参数重试，提交后丢响应时读回原报表。新版本使用新号。保留原号、注册快照和输入文件，不能只靠当前最新名单还原历史。

### 2026-12-18 实测

macOS 26.5 arm64、CPython 3.13.7、DuckDB 1.4.4，临时文件库和真实 Parquet。在仓库根运行，需 pip 可取得对应 wheel。

```sh
sh labs/duckdb-cohort-retention/verify.sh
```

脚本清理前执行以下查询。按顺序核对发布号、注册版本、访问版本、回访人数、可统计注册人数和到件数。最后一列含已交的空文件。

```sql
SELECT p.release_id, p.signup_version, p.edition, c.retained, c.observed_signups,
       (SELECT count(*) FROM published_input i WHERE i.release_id=p.release_id) AS receipts
FROM publication p JOIN published_cell c USING (release_id)
WHERE c.status='TOTAL' AND p.release_id IN ('early','corrected','old-full','new-full','replace')
ORDER BY p.release_id;
```

```text
PASS signup invalid version, schema, dates, members, count or digest: 0 headers / 0 rows
PASS signup absent, future and out-of-range rejected; sealed empty saved, replay preserves receipt
PASS signup v10 -> v11 with mini missing: 1/1 -> 0/1; concurrent v12 + mini excluded
PASS D30 same 5 visit files, dates exchanged: v10=2/2 v11=0/2; 007 distinct from 7
PASS signup v12 replacement: removed 7, no Dec 7 receipts, Dec 9 app+mini; 1/3
PASS signup same id fixed/version changes rejected; race won by v11; two child exits recovered
PASS signup publication audit [('corrected', 11, 1, 0, 1, 4), ('early', 10, 1, 1, 1, 4), ('new-full', 11, 1, 0, 2, 5), ('old-full', 10, 1, 2, 2, 5), ('replace', 12, 1, 1, 3, 5)]
PASS signup source lost a row: fresh release refused, saved report unchanged
```

`007` 和 `7` 分别在 12 月 7 日和 8 日访问。v10 两人的注册日分别为 11 月 7 日和 8 日，v11 交换注册日。8 日小程序未交时，只有 7 日对应队列可计入。补齐后，同样五份文件从 2/2 变成 0/2。v12 撤掉 `7`、保留 `007` 并补入 9 日的 K、N，只需 12 月 8、9 日的文件，只有 N 命中，结果 1/3。

另用变更前的表和代码建库，再用新版读旧报表、原号重试和发布第二份固定名单报表，均通过。未做迁移。并发限同进程多连接，子进程退出后重新打开库单独验恢复。假定受控写入，行数不能识别等量篡改，摘要不能证明源头没有漏人。未接真实上游、跨进程并发写入或 BI 推送。

官方参考见 [Parquet](https://duckdb.org/docs/1.4/data/parquet/overview.html)、[事务](https://duckdb.org/docs/1.4/sql/statements/transactions.html)和 [WITH](https://duckdb.org/docs/1.4/sql/query_syntax/with.html)。

<a id="account-map"></a>

## App 和网页各有自己的账号，D30 应该按谁去重？

**解决什么业务问题？** 11 月 7 日注册了三名会员 `007`、`7`、`M`。第 30 天，两端交了五条访问。直接把端内账号当会员号，只能命中前两人。实际上网页的 `007` 是 `M`，而 App 的 `007` 和网页的 `w` 属于同一人。

| 来源 | 本地账号 | 访问次数 | 会员归属 v1 | 更正后 v2 |
| --- | --- | ---: | --- | --- |
| App | 007 | 2 | 007 | 007 |
| App | 7 | 1 | 7 | 7 |
| 网页 | 007 | 1 | M | 7 |
| 网页 | w | 1 | 007 | 007 |

**建议怎么使用？** 已有统一会员键时用[原收件流程](../../docs/scenarios/signup-cohort-retention.md#two-source-retention)。只有端内号且有可信的完整归属表时，把每一版访问绑定到一份核准映射，先按来源和原始账号逐条查会员，再按观察日和会员去重。只有号码相似、没有归属依据时先停算。匿名访问在上游分流，不能靠猜测合并会员。

### 在批次导入前绑定归属

在仓库根运行 `sh labs/duckdb-cohort-retention/verify.sh`，依赖与原脚本一致。手工接入使用 Python 3.11+、DuckDB 1.4.4、单进程专用空闲写连接 `db`，把本实验目录放入 Python 导入路径。

1. 在新的本地文件库依次执行 [schema.sql](schema.sql) 和 [publication.sql](publication.sql)，按[注册快照](#signup-version)导入版本 20。注册名单只用统一会员号。固定名单也可使用，改为填充 `signup` 并省略发布时的 `signup_version`。
2. 调用 [enable_accounts](accounts.py) 一次，在任何收件或发布之前启用。禁止混用旧写入端、同库两种账号格式或直接改表。每个访问版与一个映射号一一对应。可信小批量对照表提供 `(origin, local_id, member_id)` 三列文本。每个来源的本地号只能出现一次，允许多个号归属同一会员。整个访问版内归属必须稳定。
3. 访问文件保留原列顺序和类型，仅把最后一列改为 `local_id VARCHAR`。不能先转整数再补零。下例 `deliveries` 是 App、网页各一对独立的 [Manifest 与 Parquet 路径](load.py)，访问版 1，观察日 12 月 7 日。代码中的日期是业务日，生产应来自可信接收记录。[可运行夹具](verify_accounts.py)包含建库、生成文件和重新打开核对的步骤。

```python
from datetime import date
from accounts import enable_accounts, bind_accounts
from load import load_batch
from publication import publish

enable_accounts(db)
links = [("app", "007", "007"), ("app", "7", "7"),
         ("web", "007", "M"), ("web", "w", "007")]
bind_accounts(db, 1, "v1", links, received_on=date(2026, 12, 10))
for manifest, path in deliveries:
    load_batch(db, manifest, path, received_on=date(2026, 12, 12), map_id="v1")
result = publish(db, "full", 1, date(2026, 11, 7), date(2026, 11, 8),
                 date(2026, 12, 12), 30, signup_version=20)
print(result.cells[0])
```

[导入事务](load.py)在检查文件是否重放前校验映射号及到件日。同一访问版、同一来源和本地号组成映射主键。先用 `ANTI JOIN` 找出没有归属的访问，存在一条就回滚整件，包括回执。再用相同三列连接，写入等量的统一会员明细。五条明细保留为三条 `007`、一条 `7`、一条 `M`，由[留存查询](report.sql)去重。上例输出 `READY`，注册 3 人，可观察 3 人，回访 3 人，留存 100%。

### 缺号、补交与更正

- 网页文件交了 `w` 和 `7`，但只有 App 登记过 `7`。不能丢掉无法关联的一行，也不能拿 App 的归属代替。网页明细与回执均为 0 行，早报是 `MISSING_WEB`，分子、分母与百分比均为空。若是文件写错，核实原件后重交正确文件和清单。只有尚未接受的那一件能这样补交。已封存的早报仍为待统计。
- 若归属表本身有误，另开访问版与映射号，重新交付相关日期的**全部应交来源**，换发布号。示例把网页 `007` 从 `M` 更正到 `7`，访问次数、业务日期和注册版本不变，文件中的访问版本改为 2。新结果为 `007` 三次、`7` 两次，去重后 2/3，旧版仍为 3/3。注册日更正走[注册版本](#signup-version)，来源增减走[观察日排期](#source-calendar)。
- 同版同号、映射内容一致时乱序重投保留首次接收日。同版换号、同号换版、同号改内容或同端重号都拒绝。账号表未收到时，新发布不能倒填历史。提交结果不明时重连，按原参数重投绑定或收件，发布按[原发布号查询](publication.py)。同一文件库只安排一个导入者，不依赖多进程抢写。
- 按下列查询核对发布与映射。结果按 `release_id` 归档，映射由访问版关联。必须同时保留原映射、访问清单和 Parquet 文件，规范化后的 `visits` 没有本地账号。映射明细少行时停止新发布，先核对上游并恢复完整副本。已发布结果可按原号读取。

```sql
SELECT p.release_id, p.edition, m.map_id, p.signup_version,
       c.observed_signups, c.retained, c.pct
FROM publication p JOIN account_snapshot m USING (edition)
JOIN published_cell c USING (release_id)
WHERE c.status='TOTAL' ORDER BY p.release_id;
```

### 2026-12-20 实测

macOS 26.5 arm64、CPython 3.13.7、DuckDB 1.4.4，合成会员、真实 Parquet 及本地 DuckDB 文件。两次完整运行，在[脚本](verify.sh)末尾核对以下输出。另在独立临时库执行上面片段及查询，得到 `full / 1 / v1 / 20 / 3 / 3 / 100.0`。

```text
PASS unscoped local numbers counted 2/3; mixed-mode replay refused
PASS duplicate/ambiguous links and wrong mode blocked; future map not used
PASS missing web mapping: 0 web receipts, 0 web visits, MISSING_WEB, no denominator
PASS 5 visits -> 007 x3, 7 x1, M x1; v1=3/3, v2=2/3, sealed empty=0/3
PASS reopened releases: morning pending, full v1=3, revised v2=2, zero=0
PASS v2 missing a link: fresh release blocked, saved report unchanged
```

原 D1、D3、D7、D14、D30 回归也通过。新增映射路径实测 App 和网页 D30。主键与行数不能证明上游归属正确，也无法发现同数改绑。此处的固定映射不适合账号回收复用、版本内换绑。另见[按访问时刻核准归属](#visit-time-owner)。未接真实身份服务、上游封存或 BI，未验证旧库迁移、大批量性能或盘中切换。

参考 DuckDB 1.4 的[反连接示例](https://duckdb.org/docs/1.4/sql/query_syntax/from.html)、[主键与唯一约束](https://duckdb.org/docs/1.4/sql/constraints.html)、[事务回滚](https://duckdb.org/docs/1.4/sql/statements/transactions.html)和[读取 Parquet](https://duckdb.org/docs/1.4/data/parquet/overview.html)。

<a id="visit-time-owner"></a>

## 账号中午换了人，为什么访客人数没变，D30 却少算一半？

**解决什么业务问题？** 11 月 7 日注册的是 A、B，X 到 11 月 8 日才注册。12 月 7 日有四次访问。当天中午，App 的 `007` 从 A 换绑给 B，`7` 从 B 换给 X。网页的 `007` 一直属于 B。

| 北京时间 | 来源与账号 | 访问当时的会员 | 错用日末归属 |
| --- | --- | --- | --- |
| 00:00:00 | App 7 | B | X |
| 11:59:59.999999 | App 007 | A | B |
| 12:00:00 | App 007 | B | B |
| 23:59:59.999999 | 网页 007 | B | B |

两种算法都是 4 次访问、2 名访客。按日末归属得到 B、X，只有 B 在目标注册队列，D30 为 50%。按访问时刻得到 A、B，D30 为 100%。因此要核对**谁回来了**，仅比较日活总数发现不了差异。

**建议怎么使用？** 采集时已有可信的统一会员号，直接用[分端收件](#evidence)。端内账号在整个访问版内始终属于同一人，可用[固定映射](#account-map)，只需要三列对照表。若会回收或换绑，增加访问时刻和有效期明细，在导入时确定会员，再复用[原留存查询](report.sql)。只有日期或当前绑定关系时，先找历史归属和原始访问。无法还原的日期保留为待核实，不能把未知访问当作无人回访。

### 在导入任务中接入

1. 用 [schema.sql](schema.sql) 和 [publication.sql](publication.sql) 初始化专用新库。收件和发布前调用 [enable_accounts(db, timed=True)](accounts.py)。一个库只用一种输入格式。保留单进程、单写入者和固定版注册名单或[注册快照](#signup-version)的前提。不要在有历史数据的库直接切模式。
2. 每个访问版绑定一个核准的 `map_id`。向 `bind_accounts` 交付 `(origin, local_id, member_id, start_us, end_us)` 列表。来源、本地账号和会员号均用文本，例如 `007` 与 `7` 分开。两个时间均为从 UTC 1970-01-01 零点起的整数微秒，按 `[start_us, end_us)` 生效。同一来源、同一账号可首尾相接，重叠就拒绝整版。允许有未绑定的空档，访问一旦落在空档就拒收。只找最近的开始时间会把已解绑账号算给旧会员。
3. 访问 Parquet 依次含 `edition INTEGER, visit_day DATE, origin VARCHAR, local_id VARCHAR, occurred_us BIGINT`。最后一列同样用 UTC 整数微秒。[收件入口](load.py)核对原清单、映射号和接收日。[时点归属](history.py)用北京时间的两个当地零点限定当天，保留前一微秒与换绑瞬间的区别。空时间或不属于所报日期的记录会让整件回滚。
4. 文件中每一行先编号，再按访问版、来源、原始账号和时段左连接。每个行号必须命中恰好一个会员。一个漏匹配和一个双匹配能抵消行数，不能只验总行数。两条相同访问仍存两条。写入的 `visits` 同时保留本地账号、访问时刻和命中时段起点，用于复核。最后按观察日与会员跨端去重。
5. 访问明细和收件回执同事务提交。换绑时间有误时，换访问版和映射号，重新交齐两端并用新发布号[发布](publication.py)。不要更新旧版。若只是未接收的文件有误，核准原单后重交该文件。提交结果未知时，重开数据库重传原清单、原文件和原映射号，已有相同回执返回 `REPLAY`。同版换表、同号换文件或换发布参数会被拒绝。

### 运行和核对

Python 3.11+、pip、DuckDB 1.4.4 及能读取 `Asia/Shanghai` 的 IANA 时区数据。从仓库根运行 `sh labs/duckdb-cohort-retention/verify.sh`。脚本把依赖装进临时目录。最后一项是[换绑与进程退出测试](verify_transfers.py)。

以下片段可在已有 DuckDB 1.4.4 的 Python 环境中从实验目录执行。夹具 `setup` 启用时点模式并导入注册版 20。`delivery` 为本地演示生成 Parquet 和清单，生产接入要独立取得已封存的清单。

```python
from pathlib import Path
from tempfile import TemporaryDirectory

import duckdb
from accounts import bind_accounts
from load import load_batch
from publication import publish
from verify_transfers import APP, WEB, TODAY, WINDOW, dec, delivery, history, setup

with TemporaryDirectory() as tmp:
    folder = Path(tmp)
    with duckdb.connect(str(folder / "demo.duckdb")) as db:
        setup(db, folder, timed=True)
        bind_accounts(db, 1, "map1", history(), received_on=dec(10))
        for source, rows in [("app", APP), ("web", WEB)]:
            manifest, path = delivery(db, folder, 1, source, rows)
            load_batch(db, manifest, path, received_on=TODAY, map_id="map1")
        result = publish(db, "first", 1, *WINDOW, signup_version=20)
        print(result.cells[0][2:])
        print(db.execute("""
            SELECT origin, local_id, member_id, occurred_us - start_us AS since_binding_us
            FROM visits WHERE edition=1 ORDER BY occurred_us
        """).fetchall())
```

第一行应为 `('READY', 2, 2, 2, 100.0)`。第二行的会员依次为 B、A、B、B。App 的 `007` 第二次访问距新绑定起点恰好 0 微秒。

### 2026-12-22 实测

macOS 26.5 arm64、CPython 3.13.7、DuckDB 1.4.4。合成账号，真实 Parquet 和本地 DuckDB 文件。完整脚本输出节选如下。

```text
CONTROL day-end: 4 visits, 2 distinct (B,X), D30=1/2
PASS invalid day/unit or unknown account: app receipts=0 visits=0 MISSING_APP
PASS app 007 noon-1us=A noon=B; 4 visits, 2 distinct (A,B), D30=2/2
PASS duplicate visits preserved; sealed empty web, 2 rows for A, D30=1/2
PASS two inputs, two inner matches, one overlap + one gap: entire file rolled back
PASS reopened: pending=MISSING_APP, first=2/2, revised=1/2; replay stable
PASS exit before commit: no app receipt or visits; after commit: REPLAY, 4 visits, D30=2/2
```

- 网页已交时，App 有一条错日、毫秒误作微秒、空时间或未知账号，另一连接看到 App 回执和明细都是 0。早报 `MISSING_APP` 的观察分母、回访人数和百分比都为空。补齐后新报才是 2/2。
- 将 App 的 `007` 换绑时刻提前 1 微秒，四次访问全部属于 B。新发布为 1/2，原号重开仍是 2/2。另在隔离库人为制造双命中与空档，普通内连接恰好输出两行，逐行核验拦住了错误。
- 子进程在写明细后、提交前退出，重开时没有 App 的明细和回执。再在提交后、回复前退出，原件重试没有重复写入。另把测试进程的时区设为洛杉矶，换绑用例仍通过。

本例要求上游提供可信且不可改写的归属版与时间精度。入库核验不能发现所有同条数的库外换人，也不能纠正设备时钟。没有实测真实身份平台、跨机并发写入、断电、旧库迁移、大批量性能或 BI 展示。

参考 [DuckDB 1.4 连接语义](https://duckdb.org/docs/1.4/sql/query_syntax/from.html)、[窗口编号](https://duckdb.org/docs/1.4/sql/functions/window_functions.html)、[非空计数](https://duckdb.org/docs/1.4/sql/functions/aggregates.html)、[事务回滚](https://duckdb.org/docs/1.4/sql/statements/transactions.html)和 [Python 时区数据](https://docs.python.org/3.13/library/zoneinfo.html)。返回[注册留存方案](../../docs/scenarios/signup-cohort-retention.md#visit-time-owner)。
