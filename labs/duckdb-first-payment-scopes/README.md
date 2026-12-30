# DuckDB：新增付费、品类首付和注册日付费分开统计

## 解决什么问题，怎么使用

用户以前玩过抽赏，今天才第一次买商城。他是商城首付，不是全站新增付费。如果先筛本月再计算「第一笔」，上月付过费的人会被算成新增。把不同产品合并为统一支付事实，在完整可用历史上先分别算全站首次和品类首次，再按报表日期取数；当天注册且付费则另外与注册日期比较。

准备 Python 3.12 或 3.13、pip 和可下载 DuckDB 1.4.4 wheel 的网络。在仓库根目录运行：

```sh
sh labs/duckdb-first-payment-scopes/verify.sh
```

脚本在隔离目录安装 DuckDB，先执行[原口径断言](verify.py)，再执行[撤销前后按批次复核](#void-as-of)、[注册日更正](#signup-history)、[会员合并与拆回](#identity-history)、[作废目标核对](#void-keys)和[逐笔更正付款归属](#payment-owner)，六组共用 [report.sql](report.sql)。最后验证[新增付费互斥拆分](#first-product-tie)。退出时清理临时库和依赖，无需连接生产库或 Quick BI。

<a id="first-product-tie"></a>
## 商城和抽赏首付相加有五人，全站为什么只有三人？

[场景与选型](../../docs/scenarios/first-payment-cohort.md#first-product-tie)。两个品类各算首次时，同一个人能贡献两次。若要解释全站新增来自哪里，按**全站第一刻**拆分，每人只占一格。只有同刻跨品类者进待核，保留在总数里。同天有先后仍归先发生的品类。

在离线报表任务封批后，用同一连接、批号和北京日期区间调用 [replay.first_products](replay.py) 和原 report。沿用 [history.sql](history.sql) 的两品类约束和单写者封批规则。[归属 SQL](first_product.sql) 先按该批的有效付款和统一身份取完整历史，按人保留最早时间的全部记录，再数不同品类。只在最后裁剪日期。订单号和导入顺序不能证明支付先后。

在仓库根目录执行上方 verify.sh，核对[独立断言](verify_first_product.py)末段。每组依次为全站新增、仅抽赏、仅商城、跨品类待核。每日后三项之和须等于第一项，且第一项须与原报表一致。

```text
batch=1 Nov30=(0, 0, 0, 0) Dec01=(3, 1, 1, 1)
batch=2 Nov30=(1, 0, 1, 0) Dec01=(2, 1, 1, 0)
batch=3 Nov30=(0, 0, 0, 0) Dec01=(3, 2, 1, 0)
DuckDB 1.4.4 first product split and replay OK
```

- 12 月 1 日零点，A 两类并列，B 两笔商城只占一人，C 抽赏早于商城 1 微秒。原报表抽赏首付 2 人、商城首付 3 人。
- 补入 A 早 1 微秒的商城付款后，A 移至 11 月 30 日。只查 12 月也不能把 A 算回来。
- 经核实作废补入的付款和 A 零点的商城付款，A 回到 12 月 1 日抽赏，11 月 30 日须覆盖为零。按原批号重读第一版结果不变。

2026-12-24 在 macOS 26.5 arm64、Python 3.13.7、DuckDB 1.4.4 内存库实测。失败按同批重查，未知批号或空区间拒绝。修正后按新批重算受影响的新旧日期，含零行，避免累加重试。时间精度不足时保留待核，须另取渠道凭据。未验真实渠道取证、并发发布和 BI 刷新。新增品类时同步扩展约束与分桶断言。

[并列排名](https://duckdb.org/docs/1.4/sql/functions/window_functions.html) · [分组示例](https://duckdb.org/docs/1.4/sql/functions/aggregates.html) · [版本源码](https://raw.githubusercontent.com/duckdb/duckdb/v1.4.4/src/function/window/window_rank_function.cpp)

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

1. 独立空库执行 [history.sql](history.sql)，导入固定的 `members(member_id, signup_day)`。上游按统一的会员与全局付款键去重，确认支付资格。付款元组为 `(event_id, member_id, product, paid_at)`，品类为 `draw` 或 `mall`。永久失效的更正元组为 `(correction_id, event_id)`。保留两列原始文本，见[编号与审批清单核对](#void-keys)。正常付款后发生退款不自动作废原事实。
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

<a id="void-keys"></a>

## 作废 007 却撤了 7，为什么全站首付人数没变？

**解决什么业务问题？** A 的抽赏付款号是 `007`，B 的商城付款号是 `7`。两人都在 12 月 1 日首次付费，只有 A 当天注册。审核确认 `007` 从未有效。若导入时把它读成数字 7，外键仍能找到 B 的付款。当天全站首付仍是 1 人，留下的会员、品类和注册日付费人数却都错了。

**建议怎么使用？** 离线核数时，先在导出端把编号保留为原始文本。在[批次入口](replay.py)验证行结构和键类型。有独立的作废审批清单时，按批号逐对比较更正号与原付款号，封存后再从库里核对。仅把同一份待导入数据抄一遍，发现不了上游已把 `007` 改写成文本 `7` 的错误。普通退款是否影响首付要另定规则。

### 接入与运行

1. 使用[按批复核的表和导入顺序](#void-as-of)。`load_batch` 的付款、更正、注册和归属参数都接收逐行列表或迭代器，每行是对应宽度的元组或列表。不要传字典、裸字符串或字节串。付款号、更正号、会员号用非空且不全为空白的字符串，保留原文。付款号须在这条数据流内跨来源唯一。
2. 审批端提供 `VoidManifest(批号, ((更正号, 付款号), ...))`，两列都要求唯一。导入端显式传 `void_manifest`，首送和重试都核对整批配对，允许换序。已确认没有更正时传 `VoidManifest(批号, ())`。参数省略或为 `None` 时信任输入配对，仅适用于已由上游独立核准的导出。如果要求独立核对但清单未到，暂停该批。
3. 传入清单时，写入前拒绝错批、缺行、重复或互换目标。通过后由 DuckDB 在同一事务内用[外键和唯一约束](history.sql)检查付款存在且只作废一次。读端用 `audit` 在一条查询中核对批头及明细。批次不存在或旧快照看不到时报告 `unknown batch`，不会当成零更正。

Python 3.12 或 3.13、pip 和 DuckDB 1.4.4。仓库根执行完整回归，依赖和示例文件库放在临时目录。

```sh
sh labs/duckdb-first-payment-scopes/verify.sh
```

若已有同版本 Python 环境，在本示例目录可单独运行 `python3 -B verify_void_keys.py`。以下用[同一组合成数据](verify_void_keys.py)演示接入。实际项目用审批来源的独立记录替代示例值。

```python
import duckdb
from replay import VoidManifest, load_batch, report
from verify_void_keys import setup, NEXT, T2, DAY, END

approved = VoidManifest(2, (("V7", "007"), ("V8", "008")))
received = [("V8", "008"), ("V7", "007")]
with duckdb.connect(":memory:") as db:
    setup(db)  # 第一批已有 007、7、008
    print(load_batch(db, 2, T2, NEXT, received, void_manifest=approved))
    approved.audit(db)
    print(db.execute("SELECT event_id, member_id FROM valid_payments_at(2) ORDER BY 1").fetchall())
    print([row[1:] for row in report(db, 2, DAY, END)])
```

### 按付款号、会员和日期验收

`SEALED` 后应保留 `[('009', 'A'), ('7', 'B')]`。008 是第三位会员 C 的另一笔无效付款。009 是 A 在 12 月 2 日的商城付款。下表五项依次是付费、全站首付、抽赏首付、商城首付、注册日付费人数。

| 第二批的结果 | 12 月 1 日留下谁 | 12 月 1 日 | 12 月 2 日 | 12 月 3 日 |
| --- | --- | --- | --- | --- |
| 上游已把目标写成文本 7，未传独立清单 | A 的 007 | 1, 1, 1, 0, 1 | 1, 0, 0, 1, 0 | 全零 |
| 按审批作废 007 和 008 | B 的 7 | 1, 1, 0, 1, 0 | 1, 1, 0, 1, 0 | 全零 |

**2026-12-19 北京时间，macOS 26.5 arm64，Python 3.13.7，DuckDB 1.4.4。** 使用按 PyPI 摘要核对的 wheel，在独立目录运行两次完整入口。原口径、补录撤销、注册日更正和会员合并回归通过。上方短例另行执行。[文件库断言](verify_void_keys.py)的输出如下。

```text
PASS wrong file: same total=1, kept 007/A, Dec 1 (1, 1, 1, 0, 1)
PASS malformed keys, wrong batch, missing, duplicate and swapped pairs rejected
PASS unknown event: rollback to 1 batch, 3 payments, 0 voids
PASS snapshot: old reader cannot audit batch 2 until the next transaction
PASS rebuilt: reordered REPLAY, kept 7/B, Dec 1 (1, 1, 0, 1, 0) Dec 2 first overall=1
PASS DuckDB 1.4.4 old report and voids preserved, temporary files removed
```

同日另用[改动前的导入模块](https://github.com/mengxiangsama/middleware-component-lab/blob/dd7a971de8878149bc8882593e90d354bb1b2a0f/labs/duckdb-first-payment-scopes/replay.py)复现。只给 007 和 7 两笔付款，误传 `{"V7": "007"}` 时，遍历字典得到键 `"V7"`，再转元组就成了 `("V", "7")`。更改字典值重发仍返回 `REPLAY`。另传 `[("V7", 7)]` 时，首次入库变成文本 `7`，原样重试反报内容冲突。新版在首次和重放前均拒绝这些格式。旧文件只读核对发现配对错误，用原始资料另建文件后清单通过，原文件内容未变。

### 失败与恢复

发生 `void manifest mismatch` 后，在只读连接按批查更正实际指向的人。确认批头存在，再用更正号逐一对照独立清单。本例第二批中，V7 应指向 007、A、draw。若查到 7、B、mall，哪怕总数相同也要暂停发布。

```sql
SELECT v.correction_id, v.event_id, p.member_id, p.product
FROM fact_void v LEFT JOIN payment_fact p USING (event_id)
WHERE v.batch_no = 2
ORDER BY v.correction_id;
```

- **本批未提交。** 格式或清单错误在写入前拒绝。如果审批与导入都指向不存在的付款，外键会让本批的新付款和前面已写的更正一起回滚。核查原始资料后，按原批号重交完整批次。
- **结果未知。** 重新连接，重送同一批号、可用时间、完整内容和审批清单。已封存且一致才返回 `REPLAY`。旧读事务要结束后再核对。核对更正通过只证明配对与所给清单相同。
- **已封错。** 停止使用受影响版本，保留原库、审批与原始导出。在独立新库从可信起点按序重建，核对每批明细和影响日期后再决定是否换库。同号修改会冲突，不能再造一笔付款或再撤另一笔来凑人数。没有可靠清单时保留争议，无法从日报反推原号。

仅验证本地单数据流、同进程单写者与独立读连接。清单在内存排序，适合有界批次。审批来源、完整性与所属数据流需另核实。未联调真实渠道、MySQL、BI 切换或多写者。没有实现原地反撤销。

[Python 元组构造](https://docs.python.org/3.13/library/stdtypes.html#tuple) · [DuckDB Python 类型转换](https://duckdb.org/docs/1.4/clients/python/conversion.html) · [写入转换](https://duckdb.org/docs/1.4/sql/statements/insert.html) · [约束](https://duckdb.org/docs/1.4/sql/constraints.html) · [事务示例](https://github.com/duckdb/duckdb/blob/v1.4.4/test/sql/transactions/test_basic_transactions.test) · [返回场景](../../docs/scenarios/first-payment-cohort.md#void-keys)

<a id="signup-history"></a>

## 补齐注册日后，为什么旧版首付日报也变了？

**解决什么业务问题？** 12 月 1 日 A、B 都首次付费。首批资料里 A 的注册日是 11 月 28 日，B 缺注册记录。第二批把两人的注册日都改为 12 月 1 日，第三批又把 A 更正到 11 月 29 日。若只冻结付款，把第一批关联到第三批的注册信息，旧报表会凭空多出一名当日注册付费会员。

**建议怎么使用？** 要按当时的输入复算人数，就同时保存原始注册快照、各批注册日更正、付款及撤销。只核对今天认可的结果时，可以直接用[全历史查询](report.sql)配当前会员快照，省去保留版本和每次选版的开销。要证明当天实际发布过什么，还需留存报表与发布记录。参见[场景选型](../../docs/scenarios/first-payment-cohort.md#signup-history)。

### 在离线导入任务接入

1. 使用上文的 Python 与 [DuckDB 1.4.4](requirements.txt)。在独立新库执行 [history.sql](history.sql)，固定 `members` 作为第一批可见的初始快照。旧版库没有更正表和表宏，保留旧库，用原快照和各批原始资料另建新库核对。只剩今天的会员表时无法还原旧值。
2. 调用 [load_batch](replay.py) 时传可选的 `signups=[(会员文本键, 北京注册日)]`，每会员每批最多一行。传 Python `date`，不晚于该批可用日。不传表示本批无变化，不能用空值删除历史。更正由上游核准，直接给出修订后的日期。需与付款、撤销共用一个批号，即使只有注册信息变化也要封存。
3. 报表调用 `report` 传已知批号。[members_at](history.sql) 将基线视作第 0 版，先限制可见批次，再按会员取批号最大的记录。按注册日期取最大值会漏掉 A 第三批往前改的更正。会员缺注册日仍计入付费和首付，只有注册日付费要求日期相等。只读一版请保留批号、日期范围和规则版本。

在本实验目录用已装上述依赖的 Python 运行这个两人例子。

```python
from datetime import date, datetime
from pathlib import Path
import duckdb
from replay import load_batch, report

day = date(2026, 12, 1)
paid = datetime.fromisoformat("2026-12-01T00:00:00+08:00")
t1, t2, t3 = [datetime.fromisoformat(f"2026-12-0{n}T09:00:00+08:00") for n in (4, 5, 6)]
with duckdb.connect() as db:
    db.execute(Path("history.sql").read_text(encoding="utf-8"))
    db.execute("INSERT INTO members VALUES ('A', '2026-11-28')")
    load_batch(db, 1, t1, [("a", "A", "draw", paid), ("b", "B", "mall", paid)], [])
    load_batch(db, 2, t2, [], [], signups=[("A", day), ("B", day)])
    load_batch(db, 3, t3, [], [], signups=[("A", date(2026, 11, 29))])
    rows = [report(db, v, day, date(2026, 12, 2))[0] for v in (1, 2, 3)]
    assert [row[5] for row in rows] == [0, 2, 1]
    assert [row[2] for row in rows] == [2, 2, 2]
```

### 重试和验证结果

2026-12-17（北京时间），macOS 26.5 arm64、Python 3.13.7、DuckDB 1.4.4。在仓库根执行 `sh labs/duckdb-first-payment-scopes/verify.sh` 两次。[文件库断言](verify_replay.py)还加入 B 当天第二笔支付、沿用初始注册日的 C 和第四批才出现的 D。核对以下输出。

```text
PASS duplicate signup: rollback leaves batches=1 payments=4 voids=0 changes=0
PASS signup retry: snapshot isolated, reordered replay, missing or changed rows rejected
PASS mixed batch: new payer and signup committed, void left Dec 2 at zero
PASS Dec 1 signup-day payers by batch=[0, 2, 1], first overall=[2, 2, 2] after reopen
PASS negative control: batch 1 payments + batch 3 signups gives 1 instead of 0
```

- 同一批内 A 出现两个日期，批头、D 的新增付款、对 C 付款的撤销及注册更正全部回滚。先核对交付清单，再用确认后的完整批重试。第四批 D 付款和注册、C 唯一一笔付款作废一起提交，12 月 1 日全站首付变成 3，12 月 2 日五项归零。
- 提交结果不明时重开库，重送原批。乱序同内容返回 `REPLAY`，漏传、少传或改动注册日都拒绝。已封存数据有误需另开下一批纠正。旧读事务看不到新批，结束事务再查可见。
- 只验单进程单写入者、独立读连接、合成数据及正常关闭后重开。该次未验证多写者、掉电恢复、会员合并或删除、历史迁移、上游交付完整性、生产 BI 或 MySQL 联调。会员归属有变化时见[后续实验](#identity-history)。

[DuckDB 窗口函数](https://duckdb.org/docs/1.4/sql/functions/window_functions.html) · [QUALIFY 示例](https://duckdb.org/docs/1.4/sql/query_syntax/qualify.html) · [事务示例](https://raw.githubusercontent.com/duckdb/duckdb/v1.4.4/test/sql/transactions/test_basic_transactions.test)

<a id="identity-history"></a>

## 老账号和新账号合并又拆回，首付日报如何复算？

**解决什么业务问题？** A 在 11 月 30 日首次抽赏付款，12 月 1 日又付一次。B 在 12 月 1 日首次买商城。两号被认定为同一人后，12 月 1 日的商城首付仍有 1 人，全站首付却应为 0。若后来查明是误合并，运营还要能解释中间那版数字。

**建议怎么使用？** 适合离线复核、有原账号明细和已核准归属记录的团队。用所查批次认定的会员归属，追溯重算该版全部有效历史，再按北京时间截取日期。没有归属变化就沿用[普通首付查询](report.sql)。要按每笔付款发生时的归属统计，需另建带生效时间的历史。只剩合并后的主号时，无法推断原付款属于谁。

### 在导出后、首付窗口计算前接入

1. 在独立新库执行 [history.sql](history.sql)。保存第一批可见的初始注册快照。后续付款和注册日更正始终写原账号，撤销引用原付款键。上游统一账号命名空间和支付资格，基线与付款使用稳定非空文本账号，跨来源同笔收款先[去重](../../docs/scenarios/daily-sales-day-boundary.md#payment-source-reconciliation)。本例不判断两个账号是否同一人。旧库缺少归属表时，保留旧库，另用初始资料和封存的原批重建。
2. 单写入者调用 [load_batch](replay.py)。可选的 `identities` 是本批**变更**，每行是两个非空文本组成的元组或列表，依次为原账号和主账号。缺省沿用上批，首次出现默认归自己。传 `("A", "B")` 把 A 全部归给 B，传 `("A", "A")` 拆回 A。不能把单个字符串当成一对账号。拆回多个账号须逐个给出变更。
3. 两端都须在本批或更早的注册资料或付款明细里出现，包含后来作废的付款。主账号必须直接归自己。已有 A → B，若要全组再并到 D，要同批把 A、B 及其余成员分别指向 D。只传 B → D 会留下 A → B → D。[check_identities](replay.py) 校验变更后的全部归属，拒绝间接指向、循环和未知账号。批内同号重复由主键拦截。首次接收时若上游漏报整组归属变更，库内无法发现，仍须核对上游封存清单。
4. [identities_at](history.sql) 按原账号取截止本批的最后归属和注册日。[report](replay.py) 用同一批的付款及撤销，先应用当批可见的[单笔归属更正](#payment-owner)，再把有效付款映射到主账号，才交给 [report.sql](report.sql) 计算全站和各品类最早日。同一天的多笔付款按主账号去重。全站与各品类可以分别有不同的首付日。
5. **本例约定**同一人的注册日取全组最早的注册日，包含尚未付款的账号。只要一号缺注册资料，整组仍计付费和首付，但暂不计入注册日付费，补齐后另批重算。这个人数只统计能确认的会员。若业务用主号注册日或要求资料齐全才能出报表，需调整规则并单独留版。

### 最小复现

仓库根运行下方命令，依赖与上文相同。入口在临时目录安装固定版本，自动清理。核对末尾的 [六批文件库测试](verify_identity.py)。

```sh
sh labs/duckdb-first-payment-scopes/verify.sh
```

已有 Python 3.12 或 3.13 和 DuckDB 1.4.4 时，也可以在本实验目录运行下面的双账号示例。

```python
from datetime import date, datetime
from pathlib import Path
import duckdb
from replay import load_batch, report

def ts(day, time):
    return datetime.fromisoformat(f"2026-{day}T{time}+08:00")

with duckdb.connect() as db:
    db.execute(Path("history.sql").read_text(encoding="utf-8"))
    db.execute("INSERT INTO members VALUES ('A','2026-11-30'),('B','2026-12-01')")
    pay = [("old", "A", "draw", ts("11-30", "23:59:59.999999")),
           ("again", "A", "draw", ts("12-01", "00:00:00")),
           ("shop", "B", "mall", ts("12-01", "01:00:00"))]
    load_batch(db, 1, ts("12-04", "09:00:00"), pay, [])
    load_batch(db, 2, ts("12-05", "09:00:00"), [], [], identities=[("A", "B")])
    load_batch(db, 3, ts("12-06", "09:00:00"), [], [], identities=[("A", "A")])
    for v in (1, 2, 3):
        print(v, report(db, v, date(2026, 12, 1), date(2026, 12, 2))[0][1:])
```

输出的五列依次为当日付费、全站首付、抽赏首付、商城首付、注册日付费人数。

```text
1 (2, 1, 0, 1, 1)
2 (1, 0, 0, 1, 0)
3 (2, 1, 0, 1, 1)
```

在上述连接关闭前用 `db.execute(...).fetchall()` 分别核对。第二批 A 与 B 都归 B，A 的注册日仍是 11 月 30 日。原付款始终是 A 两笔、B 一笔。

```sql
SELECT member_id, person_id, signup_day FROM identities_at(2) ORDER BY member_id;
SELECT member_id, count(*) FROM payment_fact GROUP BY member_id ORDER BY member_id;
```

### 回滚、复核和实测范围

**2026-12-18 北京时间，macOS 26.5 arm64，CPython 3.13.7，DuckDB 1.4.4。** 从 PyPI 获取并按官方 SHA-256 核对 wheel 后，用本轮临时包目录离线安装。完整入口两次通过，原口径、补录撤销、注册更正均回归。上面的短例与 SQL 单独核对。以下是新增文件库输出。

```text
PASS original accounts at batch 2: Dec 1 first overall=1, corrected=0
PASS malformed assignments and invalid payment member keys rejected
PASS chain/cycle/unknown/duplicate rejected: batches=2 payments=4 voids=0 signups=0 links=2
PASS snapshot, split and reordered merge replay; omitted/changed links rejected
PASS reopen: Dec 1 payers=[2, 1, 2] first overall=[1, 0, 1] first mall=[1, 1, 1] signup-day=[1, 0, 1]
PASS merged with void: Nov 30 zero, Dec 1 first overall/draw/mall=1/1/1 signup-day=[0, 1, 0] original accounts retained
PASS DuckDB 1.4.4 identity history
```

- 前三批在短例基础上增加 B 的第二笔商城付款和未付款账号 C。按原号算第二批会多出一名全站新增。错误映射批另带 D 的付款、撤销和注册更正，失败后仍为两批、四笔原付款、两条归属变更，撤销与注册更正均为零。先核对清单，再以修复后的整批重试。
- 第四批把 A、B、C 直接归给新付款账号 D，同时撤销 A 的 11 月付款并更正 A 的注册日。11 月 30 日五项归零，12 月 1 日全站、抽赏、商城的首付人数各为 1。D 缺注册日，第五批补齐，第六批又把未付款 C 的注册日改早，注册日付费人数依次为 0、1、0。
- 提交结果未知时按原批号重送完整内容，变更行换序可重放，漏传或改动会拒绝。已封存后发现误合并就另开批次纠正。旧读事务仍读旧批，结束后重读。正常关闭再只读重开，逐日逐列核对六批结果，原付款账号未变。
- 代价是保留原始资料和全历史重扫。仅验证同进程单写者与独立读连接，未验真实身份判定、单账号按订单拆人、删除、迁移、多写者、崩溃恢复、MySQL 联调或 BI 发布。复算输入不能证明看板当时已经发布。

[DuckDB 1.4.4](https://github.com/duckdb/duckdb/releases/tag/v1.4.4) · [QUALIFY 示例](https://duckdb.org/docs/1.4/sql/query_syntax/qualify.html) · [聚合及空值](https://duckdb.org/docs/1.4/sql/functions/aggregates.html) · [表宏](https://duckdb.org/docs/1.4/sql/statements/create_macro.html) · [事务与回滚](https://duckdb.org/docs/1.4/sql/statements/transactions.html) · [官方事务用例](https://github.com/duckdb/duckdb/blob/v1.4.4/test/sql/transactions/test_basic_transactions.test) · [场景与备选方案](../../docs/scenarios/first-payment-cohort.md#identity-history)

<a id="payment-owner"></a>
## 只有一笔付款挂错会员，首付日报怎么改？

**解决什么业务问题？** A 上月已付过抽赏。12 月 1 日商城付款 `007` 和抽赏付款 `7` 都记在 A 名下，其实 `007` 属于当天注册的 B。整号合并会把上月历史一起带过去，B 的首次付费就消失了。需要只改这笔付款对应的账号，还能复核更正前的日报。

**建议怎么使用？** 有完整付款历史、稳定的文本付款号和已核准的逐笔更正时，在单写入者的离线库追加归属变更。原付款、付款日和产品保持原样。代价是保留原批并重算历史。两号确属同一人时用[整号合并](#identity-history)，收款事实无效时用[按原付款号作废](#void-keys)。本例只影响报表，不能用来转账或处理退款。

### 在首付窗口之前改归属

1. 用 [history.sql](history.sql) 建独立新库。旧库缺表或仍用旧版宏时，保留旧库，另库从完整原始批次重建。缺失的归属历史不能从人数推回。付款号须在这条流内跨来源唯一，保留前导零。
2. 在 [load_batch](replay.py) 的 `owner_changes` 传四列，依次为付款号、预期原账号、预期归属修订号和目标账号。预期原账号是上一批该付款的实际账号，合并后的主号不能替代。修订号初始为整数 0，此后取该笔上次更正的批号。审批时固定四列，重试不能临时换成最新值。
3. [事务校验](replay.py)要求上批已有有效付款，目标账号在本批或更早的注册或原付款资料中存在。每笔每批最多一次，拒绝同批新付款立即改号、同批作废、旧修订、原号不符和无变化的指令。失败会回滚该批的付款、作废、注册、整号归属及逐笔更正。核实后再试。已提交的批次用原号、原时间和完整内容重放，允许换序。已封批的错误归属通过新批纠回。
4. [payment_owners_at](history.sql) 按批号取每笔最近一次更正，排除截至该批已作废的原付款号。再按同批整号归属映射到人，沿用[全历史首付窗口](report.sql)和注册日规则，最后截取北京时间日期。纠正旧付款可能让原会员的首付后移，也可能让新会员的首付提前，两侧都要重算。

### 最小接入与核对

在本实验目录用 Python 3.12 或 3.13、DuckDB 1.4.4 运行以下片段。结果依次为当日付费、全站首付、抽赏首付、商城首付、注册日付费人数。另查每笔的账号和修订号。

```python
from datetime import date, datetime
from pathlib import Path

import duckdb
from replay import load_batch, report

start, end = date(2026, 12, 1), date(2026, 12, 2)
def ts(s):
    return datetime.fromisoformat("2026-" + s + "+08:00")

with duckdb.connect() as db:
    db.execute(Path("history.sql").read_text(encoding="utf-8"))
    events = [("old", "A", "draw", ts("11-30T23:59:59")),
              ("007", "A", "mall", ts("12-01T00:00:00")),
              ("7", "A", "draw", ts("12-01T00:01:00"))]
    load_batch(db, 1, ts("12-02T09:00:00"), events, [],
               signups=[("A", date(2026, 11, 30)), ("B", start)])
    load_batch(db, 2, ts("12-03T09:00:00"), [], [],
               owner_changes=[("007", "A", 0, "B")])
    for n in (1, 2):
        print(n, report(db, n, start, end)[0][1:])
        print(db.execute("""
            SELECT event_id, member_id, owner_revision FROM payment_owners_at(?)
            WHERE event_id IN ('007','7') ORDER BY event_id
        """, [n]).fetchall())
```

```text
1 (1, 0, 0, 1, 0)
[('007', 'A', 0), ('7', 'A', 0)]
2 (2, 1, 0, 1, 1)
[('007', 'B', 2), ('7', 'A', 0)]
```

从仓库根复跑[八批文件库断言](verify_owner.py)和原有回归。需要 pip 和对应平台的 wheel，[入口](verify.sh)在临时目录安装并清理。

```sh
sh labs/duckdb-first-payment-scopes/verify.sh
```

2026-12-20，北京时间，macOS 26.5 arm64、CPython 3.13.7、DuckDB 1.4.4。上方片段和完整脚本均实跑。在线安装和用本轮核对过摘要的本地 wheel 复跑结果一致，退出码 0。

```text
CONTROL whole-account merge: Dec 1 (1, 0, 0, 1, 0)
CONTROL upstream sent 7 instead of 007: Dec 1 (2, 1, 1, 1, 1)
PASS old snapshot excludes batch 2; 007 to B, 7 stays A: Dec 1 (2, 1, 0, 1, 1)
PASS person rejected as source; correction during merge survives split: 007 A revision 4
PASS A-B-A stale revision 0 rejected; rollback batches/payments/voids/signups/links/moves (5, 3, 0, 3, 2, 2)
PASS batch 6 reordered REPLAY; omitted, stale or changed conflicts; void 007 keeps 7; no revival
PASS reopen 8 batches: Dec 1 first overall [0, 1, 0, 0, 0, 2, 1, 0]
PASS DuckDB 1.4.4 payment owner history, temporary database removed
```

- 第 2 批只改 `007`，旧读事务结束后才可见。第 3 批将 B 合入 A。第 4 批把这笔付款从 B 改回 A，第 5 批拆号，付款仍归 A。此时旧指令虽然原号仍匹配 A，修订号 0 已过期，单独送和夹在混合批次里都被拒绝。
- 第 6 批按修订号 4 将 `007` 改给 B，另将 `7` 改给 C。第 7 批作废 `007` 后只剩 C 在当天首次付费。第 8 批将 `7` 还给老客 A，当天新增归零。只读重开仍可查到各版，源表三笔都保留 A。
- **审批边界**　两个号原来同属 A 且都是修订号 0。上游若把文本 `007` 错写成同样存在的 `7`，未传[归属清单](#owner-approval)时校验仍可能通过。对照中全站新增同为 1，抽赏首付却从应有的 0 变成 1。须用独立审批原件核对付款号及变更内容，本例没有验证真实审批、完整交付、多写入者、MySQL 联调或 BI 展示。

[DuckDB 1.4.4](https://github.com/duckdb/duckdb/releases/tag/v1.4.4) · [窗口筛选](https://duckdb.org/docs/1.4/sql/query_syntax/qualify.html) · [上游表宏用例](https://github.com/duckdb/duckdb/blob/v1.4.4/test/sql/catalog/function/test_table_macro.test) · [反连接](https://duckdb.org/docs/1.4/sql/query_syntax/from.html) · [事务](https://duckdb.org/docs/1.4/sql/statements/transactions.html)

<a id="first-changes"></a>
## 两人互换首付品类，日报人数没变，怎样发现？

[首付名单核对](../../docs/scenarios/first-payment-cohort.md#first-changes)用在离线封批之后、覆盖报表之前。在同一历史库调用 [first_changes(db, before, after, start, end)](replay.py)，传两个已封批号和北京日期左闭右开区间。只关心规模可用上面的 first_products，逐人复核需要额外扫描两版历史。

[差异查询](first_changes.sql)分别按当批的有效付款及统一身份保留最早一刻的所有品类，跨类并列记 pending。全外连接返回人、旧日、旧类、新日、新类。任一侧在区间内就检查差异，空侧表示那一版没有有效首付。相同首日和品类下的付款号替换不在输出内。身份拆并可能出现一侧缺失，应查审批再处理。

从仓库根运行 `sh labs/duckdb-first-payment-scopes/verify.sh`。[断言](verify_first_product.py)先用独立内存库交换两笔付款归属，原日报和互斥拆分逐行不变。下一批补入 A 的更早付款，作废 B 的唯一付款，新增 C 的跨类同刻付款。只查十二月仍列三人，只查十一月仅 A。后续 batch 输出属于原来的并列实验。

```text
same totals: A draw->mall, B mall->draw; next: A Dec01->Nov30, B removed, C pending
batch=1 Nov30=(0, 0, 0, 0) Dec01=(3, 1, 1, 1)
batch=2 Nov30=(1, 0, 1, 0) Dec01=(2, 1, 1, 0)
batch=3 Nov30=(0, 0, 0, 0) Dec01=(3, 2, 1, 0)
DuckDB 1.4.4 first product split and replay OK
```

2026-12-26，macOS 26.5 arm64、Python 3.13.7、DuckDB 1.4.4。未知批拒绝，同批对比为空，后续导入后重读原差异仍相同。失败时固定两批重查，按涉及的新旧日期重算覆盖，避免重复累加。仅验证本地单写者查询，未验证真实审批、多写者发布或 BI 刷新。

[上游表宏测试](https://raw.githubusercontent.com/duckdb/duckdb/v1.4.4/test/sql/catalog/function/test_table_macro.test) · [全外连接](https://duckdb.org/docs/1.4/sql/query_syntax/from.html) · [空值比较](https://duckdb.org/docs/1.4/sql/data_types/nulls.html)

<a id="payment-fold"></a>
## 首付批次为什么会混入封批之后才发生的付款？

[首付报表](../../docs/scenarios/first-payment-cohort.md#payment-fold)导入同一地区的付款与封批时间时，Python 对共享同一 tzinfo 对象的 datetime 直接比较会忽略 fold。2026-11-01 纽约第一次 01:45 是 05:45 UTC，第二次 01:15 已到 06:15 UTC。旧版按钟面先后误收了后一笔。

在[导入函数](replay.py)调用 load_batch 前由上游提供带偏移的时间，或明确指定重复时段第一次 fold=0、第二次 fold=1。函数按 UTC 判断先后，DuckDB TIMESTAMPTZ 保存时刻，report 按北京日期出数。晚付数据应移入正确批次，未封存的批号可修正后重试。若旧批次已误封，按权威清单在隔离库重建并对账，不能篡改已发布快照。

使用上述 Python 和 DuckDB 依赖，另需系统 IANA 时区库或 Python tzdata。运行：

~~~sh
sh labs/duckdb-first-payment-scopes/verify.sh
~~~

2026-12-28，macOS 26.5 arm64、Python 3.13.7、DuckDB 1.4.4。[回拨测试](verify_replay.py)单独两次及完整脚本一次均输出：

~~~text
PASS fold: future=2 rejected, empty=0, UTC replay, Beijing first=2
~~~

两次分别尝试导入回拨后的 01:15 和 01:45，封批时间均为第一次 01:45。拒绝后批次表和支付表各零行。再以第二次 01:15 封批，先前的 01:45 及等于封批时间的付款均入库。切换为 UTC 重放同一批号没有新增记录。只读重开后北京 11 月 1 日全站首付 2 人，抽赏、商城各 1 人。按截止时刻选批仍使用严格小于，截止时间再加一微秒才选中该批。仅验证单写者本地文件库，未验证无偏移数据的推断、春季跳时、渠道接入或 BI 发布。

[datetime 比较规则](https://raw.githubusercontent.com/python/cpython/v3.13.7/Doc/library/datetime.rst) · [zoneinfo 回拨示例](https://raw.githubusercontent.com/python/cpython/v3.13.7/Doc/library/zoneinfo.rst) · [DuckDB 时间类型源码](https://raw.githubusercontent.com/duckdb/duckdb/v1.4.4/src/include/duckdb/common/types/timestamp.hpp)

<a id="owner-approval"></a>
### 付款改归属前核对审批，重开后复核旧批

**解决什么业务问题？** 两笔有效付款属于同一账号，误转其中一笔也能通过外键和修订检查。

**建议怎么使用？** 在单流单写入的批次导入器中，从独立审批源读取清单，保持编号为文本。不能把待导入行复制成审批。接续 [setup](verify_owner.py) 的第一批，第二批仅移动商城付款。

```python
from datetime import timedelta
from replay import OwnerManifest, load_batch
from verify_owner import T1, setup

setup(db)  # 空的 DuckDB 测试连接
approved = OwnerManifest(2, (("007", "A", 0, "B"),))
incoming = [("007", "A", 0, "B")]
result = load_batch(db, 2, T1 + timedelta(days=1), [], [],
                    owner_changes=incoming, owner_manifest=approved)
approved.audit(db)
```

- 在 [load_batch](replay.py) 写入或判断重放之前，逐行检查类型，按批号和四列完整比对，允许换序。传 `OwnerManifest(2, ())` 表示确认本批没有归属变更，省略参数表示信任上游选单。清单只覆盖归属变更。
- 错单、漏行、多行或目标不符时，核对两端原件再重送完整批次。提交结果未知时重开连接，按原时间、原批号、原清单及原内容重试，已封且一致应返回 `REPLAY`。在新快照调用 `audit`，未知批与已封空批分开处理。已封错批先停发，用当前修订号另批纠正并重算受影响日期，保留旧版。
- 2026-12-30，macOS 26.5 arm64，Python 3.13.7，DuckDB 1.4.4。安装本目录 requirements.txt 中的依赖后，在此运行 `python3 -B verify_owner.py`。12 月 1 日依次列付费、全站首付、抽赏首付、商城首付、注册当天付费人数。第一行是省略清单的错误对照。

```text
CONTROL upstream sent 7 instead of 007: Dec 1 (2, 1, 1, 1, 1)
PASS approved 007, reopen and replay: Dec 1 (2, 1, 0, 1, 1)
```

另验两行换序、错批重放拒绝及后续改归属后核对旧批。未验证审批真实性、多写者或下游刷新。参考 DuckDB 1.4 [事务](https://duckdb.org/docs/1.4/sql/statements/transactions)及 [Python 连接](https://duckdb.org/docs/1.4/clients/python/dbapi)。
