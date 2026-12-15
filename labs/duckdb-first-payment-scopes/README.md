# DuckDB：新增付费、品类首付和注册日付费分开统计

## 解决什么问题，怎么使用

用户以前玩过抽赏，今天才第一次买商城。他是商城首付，不是全站新增付费。如果先筛本月再计算「第一笔」，上月付过费的人会被算成新增。把不同产品合并为统一支付事实，在完整可用历史上先分别算全站首次和品类首次，再按报表日期取数；当天注册且付费则另外与注册日期比较。

准备 Python 3.12 或 3.13、pip 和可下载 DuckDB 1.4.4 wheel 的网络。在仓库根目录运行：

```sh
sh labs/duckdb-first-payment-scopes/verify.sh
```

脚本在隔离目录安装 DuckDB，先执行[原口径断言](verify.py)，再执行[撤销前后按批次复核](#void-as-of)，两者共用 [report.sql](report.sql)。退出时清理临时库和依赖，无需连接生产库或 Quick BI。

## 在哪里接入

1. 先把两处真实支付事件映射成稳定事件 ID、会员、产品、实际付款时间和结算状态。合成样例仅取 PAID；真实业务需确定支付成功条件、退款、补单、币种或点数，不能把创建时间当支付时间。
2. 在 `qualified` 把付款时间统一换算为北京时间，再在 `ranked` 用两个窗口：按会员取最早支付日，按会员和产品取最早产品支付日。表只保留部分历史时，先确认有效首付基线，或明确标记「自某日以来首次」，不能把截断历史当全量。
3. 最外层才筛报表日期。对全站与品类各自按会员去重；「当日注册付费」另看注册日期。获客渠道是会员维度，抽赏／商城是交易类别，不能共用一个字段。样例用左连接，缺注册信息不把该会员从总人数删掉。
4. 若要找具体第一笔订单而不是第一天，需用付款时间和稳定事件 ID 做明确排序。跨多个日期求独立付费人数时，需要跨期重算，不能相加每天人数。

## 如何核对

| 北京业务日 | 付费会员 | 全站首付 | 抽赏首付 | 商城首付 | 注册日付费 |
| --- | ---: | ---: | ---: | ---: | ---: |
| 12 月 1 日 | 3 | 2 | 1 | 2 | 1 |
| 12 月 2 日 | 2 | 0 | 1 | 1 | 0 |

A 在 11 月 30 日已付过；12 月 1 日凌晨再次支付并首买商城。把历史错误地裁到 12 月 1 日，就会把 A 计入全站与抽赏新增，两个指标从 2、1 错变为 3、2。待支付订单不参与任何人数。样例仅验证真实 DuckDB 执行合成事实与北京时间边界，不核对线上业务口径、明细或看板。

原口径于 2026-12-05 在 Debian 13 x86_64、Python 3.12.16、DuckDB 1.4.4 [实测](https://github.com/mengxiangsama/middleware-component-lab/commit/3906577b906136ecf3706373f2ae82ad39634685)。

<a id="void-as-of"></a>

## 付款后来被撤销，怎样复核当时的首付日报？

**解决什么业务问题？** 同一份 11 月和 12 月日报，补录和撤销先后改变历史。要分别复算各批已知的全站首付、品类首付和注册日付费，解释差异，并且在导入失败时仍能读到上一批。

**建议怎么使用？** 仅需单次核数时用上面的全历史查询。若需要按资料版本复核，保留首次完整导出和有序的后续增量，使用下面的单写入者流程。它会重新扫描历史，适合离线对账。在线校正、固定发布结果的选型见[首付场景](../../docs/scenarios/first-payment-cohort.md#void-as-of)。

### 在导出和报表之间接入

1. 独立空库执行 [history.sql](history.sql)，导入固定的 `members(member_id, signup_day)`。上游按统一的会员与全局付款键去重，确认支付资格。付款元组为 `(event_id, member_id, product, paid_at)`，品类为 `draw` 或 `mall`。永久失效的更正元组为 `(correction_id, event_id)`。正常付款后发生退款不自动作废原事实。
2. 每个封存批次用独占的空闲写连接调用 [load_batch](replay.py) 一次，参数依次为连接、从 1 开始的连续批号、严格递增的资料可用时间、付款列表、更正列表。时间传有时区的 Python datetime，精度为微秒。可用时间由上游清单给出，与付款发生时间和数据库提交时间分开。先核对清单、行数和交付范围，空批也须确认。样例能拒绝跳号、倒签和未知原付款，无法发现上游漏行或尚未送达的尾批。
3. 首选直接传已记录的批号。按时刻核对时，先确认清单已完整送达该时刻，再用 `batch_before` 取可用时间严格早于截止的最大批号并保存。没有适用批号就报错。`valid_payments_at` 限制两侧批号，再用 ANTI JOIN 排除无效付款。[report.sql](report.sql) 先对全部剩余历史求最早日，再取北京时间左闭右开的显示区间。[report](replay.py) 补齐无交易日期。

在[示例数据](verify_replay.py)三批均提交后，可在示例目录用同一个库连接 `db` 运行下列查询。

```python
from datetime import date, datetime
from replay import batch_before, report

version = batch_before(db, datetime.fromisoformat("2026-12-06T09:00:00+08:00"))
rows = report(db, version, date(2026, 11, 30), date(2026, 12, 4))
assert version == 2 and [row[2] for row in rows] == [1, 1, 0, 1]
```

### 核对三版与失败恢复

2026-12-15，北京时间，macOS 26.5 arm64、Python 3.13.7、DuckDB 1.4.4，合成付款，真实临时文件库。仓库根执行 `sh labs/duckdb-first-payment-scopes/verify.sh`，两次均先通过原口径，再得到以下输出。向量依次对应 11 月 30 日、12 月 1、2、3 日。

```text
PASS backfill: 11/30 23:59:59.999999 moves A before the December display window
PASS failed batch: 6 payments, 0 voids, batch 3 unavailable, batch 2 unchanged
PASS snapshot: existing reader sees 2, new read at cutoff sees 2, one microsecond later sees 3
PASS replay: reordered batches unchanged, payload conflicts and duplicate void rejected
PASS batch 1: first overall=[0, 2, 0, 1], first mall=[0, 1, 1, 1]
PASS batch 2: first overall=[1, 1, 0, 1], first mall=[1, 1, 0, 1]
PASS batch 3: first overall=[0, 2, 0, 0], first mall=[0, 1, 1, 0]
PASS negative control: unbounded voids erase 11/30 in batch 2, bounded replay retains 1
```

- 三批分别于 12 月 4、5、6 日北京时间 09:00 可用。第一批 A 在 12 月 1 日零点付抽赏，次日付商城。第二批补进零点前一微秒的商城付款。第三批撤销补录，全站与商城首付各自移回原日。B 同日两笔只撤一笔，人数保留。C 缺注册信息，唯一付款撤销后 3 日五项全为零。反例只限制付款批号，提前用第三批撤销，第二批 11 月 30 日的 1 人就丢了。
- 批号、可用时间和内容一致时乱序重送返回 `REPLAY`。同号改内容或时间要核对源文件，跨批重复撤销会被唯一键拒绝。末条引用不存在的付款时，批头、新付款和此前写入的更正一起回滚。修正未提交批后整批重试。若提交结果不明，重新打开库，用原批原内容核对，避免另编批号补扣。
- 同一进程两个连接，已开始读取的事务在第三批提交后仍只见第二批。新读恰在截止点取第二批，晚一微秒取第三批。关闭后只读重开，逐日核对全部五项指标。调用方需限制写权限，只通过导入接口追加。直接修改底表会破坏复核前提。
- 维表、资格或算法变化需要随批保留相应版本。本例未测多写者、崩溃恢复、撤销再恢复、真实渠道、MySQL 联调或 BI 发布。

[官方版本](https://github.com/duckdb/duckdb/releases/tag/v1.4.4) · [事务](https://duckdb.org/docs/1.4/sql/statements/transactions.html) · [事务示例](https://raw.githubusercontent.com/duckdb/duckdb/v1.4.4/test/sql/transactions/test_basic_transactions.test) · [ANTI JOIN](https://duckdb.org/docs/1.4/sql/query_syntax/from.html) · [表宏](https://duckdb.org/docs/1.4/sql/statements/create_macro.html) · [带时区时间](https://duckdb.org/docs/1.4/sql/functions/timestamptz.html) · [窗口函数](https://duckdb.org/docs/1.4/sql/functions/window_functions.html)
