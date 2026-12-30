# pandas merge_asof：订单对账只能取当时已生效的价格

**解决什么问题：** 报价每隔几秒变化。订单在 10:00:04 提交，上一报价是 1190 分，10:00:05 有新价 1490 分。按“时间最近”连接会把尚未生效的新价补给历史订单。

**建议怎么使用？** 核价前先[验证原始时间](#raw-clock)。满件后整行换价时，[先选整版再按原行件数查档](#tier-pricing)。组合支付还要查[每笔收款分到了哪一行](#payment-lines)。同仓同款有不同价目表时，先[按下单时采用的价目表隔离](#price-book)。若订单叠加优惠，先[分开核对优惠前单价与行入账](../../docs/scenarios/order-price-reconciliation.md#discount-audit)。[联调示例与结果](../mysql-order-discount-allocation/README.md#discount-audit)使用 [discount_audit.py](discount_audit.py)。若只作废指定版本，看[按版本回退](#cancel-revision)。若上游允许暂停报价，先看[撤价和恢复](#withdrawal)。若只允许晚到或追溯改价，先看[按接收时点回放](#receipt-cut)。只核对给定报价表里的已生效价格时，先统一时区和主键类型，按订单时间、报价生效时间分别全表升序，不能把仓库列放在时间前面排序。用 `by=["warehouse", "sku"]` 隔离报价范围，`direction="backward"` 只取当时或之前，`tolerance=pd.Timedelta("30s")` 限制报价有效年龄。同仓同 SKU 同一生效时间有多个修订时，先按约定版本去重；找不到有效报价保留未知并送对账，别补 0 或借用别仓。

下列命令在仓库根目录执行，使用 Python 3.13 和新虚拟环境。已有同名环境时请另选目录。

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r labs/pandas-effective-price-at-order/requirements.txt
.venv/bin/python -B labs/pandas-effective-price-at-order/verify.py
```

2026-12-07 在 Linux 使用 pandas 2.2.3 和 Python 3.12.16 注入合成数据，验证最近匹配误取 1490 分，向后匹配按修订取 1190 分，西仓同刻独立取 990 分，年龄 30 秒通过、31 秒未知；从未有报价也未知。用分为整数并保留空值。没有接报价 API、流水或支付系统；真实回放还可能需要“何时收到修订”的记账时间，不能只按生效时间事后倒灌。示例只对账，不替代订单成交时保存的价格快照。

[pandas merge_asof](https://pandas.pydata.org/pandas-docs/version/2.2.3/reference/api/pandas.merge_asof.html) · [上游测试](https://github.com/pandas-dev/pandas/blob/v2.2.3/pandas/tests/reshape/merge/test_merge_asof.py)

<a id="receipt-cut"></a>
## 补录报价后，怎样同时复核下单时所知和事后修订？

**建议保留三份值。** 订单行保存的成交单价、下单时已接收且已生效的报价、复核截止时已接收且下单时已生效的报价。后两份只作参考，按同一行与快照比，避免把补录误当成原单差错。见[场景选择与相邻问题](../../docs/scenarios/order-price-reconciliation.md)。

### 输入和算法

在离线对账服务使用 [reconcile.py](reconcile.py)。入口接收两个 pandas DataFrame 和一个带时区的复核时点。本节以单一来源、单一价目表、币种、商品单价口径和已封存批次为前提，测试数据构造见 [example](verify_replay.py)。

| 输入 | 字段与约定 |
| --- | --- |
| 订单行 | `order_id, line_id` 联合唯一，`ordered_at` 为下单时点，`snapshot_cents` 为原行单价，允许缺失。 |
| 报价 | `effective_at` 起生效，`received_at` 是该计价系统实际可读的时点，`revision` 为从 1 起的整数，普通报价的 `cents` 为整数分。撤价另见[动作列约定](#withdrawal)。 |
| 共用 | `warehouse, sku` 为非空字符串，保留前导零。时间带明确偏移，程序统一为 UTC。所有金额为非负整数，不接受浮点价。 |

1. 拒绝重复订单行、晚于复核截止的订单和没有可信时间的输入。报价先按接收时点截到本批，截止点本身计入。相同仓、SKU、生效时点和修订号只能对应一种动作和金额组合。相同内容重投取首次接收时间，冲突中止整批。缺接收时间时无法判定应归属哪批。
2. 给报价按生效时点、修订号升序编号。下单视角按生效与接收中较晚的时点排列。每仓每 SKU 用累计最大编号保留至当时为止优先级最高的报价。迟到的旧生效价不能覆盖更新的生效价，即使旧价修订号较高。复核视角已按截止过滤，直接按生效时间排列。
3. 两次 `merge_asof` 都按下单时点向后查找，允许时间相等。再按**下单时间减生效时间**判断是否超过 30 秒。在接收时间轴上直接套 30 秒容差会让晚到报价续期。新生效价替代旧价，所有普通定价共用同一有效年龄。暂停报价不按价格年龄自动失效。
4. `then_`、`audit_` 各自带生效时间、接收时间、修订、分值、差额和状态。无候选为 `NO_QUOTE`，过期为 `STALE`，两者都不输出可用价格。有效报价缺快照时为 `NO_SNAPSHOT`。另查 `snapshot_missing` 能识别同时缺快照和报价的行。只对资料齐全的行给出 `MATCH` 或 `DIFFERENT`。

### 运行和核账

在本页开头的虚拟环境中，从仓库根运行下列命令，保留 Python 断言。

```sh
.venv/bin/python -B labs/pandas-effective-price-at-order/verify_replay.py
```

要读回具体修订，可在仓库根运行下面的片段。示例时间起点是北京时间 10:00:00。1190 分立即可见，1290 分在第 7 秒收到，修订同一起点。1490 分从第 5 秒起生效，第 12 秒才收到。

```sh
.venv/bin/python -B - <<'PY'
import sys
sys.path.insert(0, "labs/pandas-effective-price-at-order")
from reconcile import reconcile
from verify_replay import at, example

orders, prices = example()
for second in (8, 16):
    rows = reconcile(orders, prices, at(second))
    print(second, rows.then_cents.tolist(), rows.audit_cents.tolist())
    print(rows[["order_id", "line_id", "then_revision", "audit_revision"]].to_string(index=False))
PY
```

第 8 秒和第 16 秒复核，当时价都为 1190、1190、1290。复核价从 1290、1290、1290 变为 1290、1290、1490。O2/a 的复核修订从 2 变为 1，因为第 5 秒的报价有更新的生效时点。O1 两行始终不能引用第 5 秒的报价。

### 2026-12-19 实测

macOS 26.5 arm64、CPython 3.13.7、pandas 2.2.3、NumPy 2.2.6。独立虚拟环境重跑原脚本，关键输出一致。下列结果来自[回放测试](verify_replay.py)。

```text
O1/a snapshot=1190 then=1190 delta=0 audit=1290 delta=-100
O1/b snapshot=1200 then=1190 delta=10 audit=1290 delta=-90
O2/a snapshot=1290 then=1290 delta=0 audit=1490 delta=-200
PASS replay stable; later conflict excluded until cutoff; conflict and duplicate line rejected
PASS true zero at 30s; stale at 31s; no quote, no snapshot and one-cent mismatch distinct
PASS 264 lines x 2 cutoffs x 2 views = 1056 independent checks
```

另验缺匹配时普通整数修订 9007199254740993 经浮点列变成 9007199254740992，pandas 可空整数 `Int64` 保留原值。九个独立反例均触发预期断言，包括只看生效时间、改用最晚接收、忽略截止、按接收时间续期和取最近报价。恢复后通过。

重复计算不写源数据。源端并发补录要保留不可变输入和真实接收日志，纠错应以新修订进入新批次。仅固定复核时间无法防止覆盖旧记录。结果只供核查，不执行补扣、退差或回填。这组回放只含普通定价，另有[撤价实测](#withdrawal)。未验证直接连接源库、促销叠加、实时流处理或大批量内存消耗。

[pandas 2.2.3 合并示例](https://pandas.pydata.org/pandas-docs/version/2.2.3/user_guide/merging.html) · [分组累计最大值](https://pandas.pydata.org/pandas-docs/version/2.2.3/reference/api/pandas.core.groupby.DataFrameGroupBy.cummax.html) · [可空整数](https://pandas.pydata.org/pandas-docs/version/2.2.3/user_guide/integer_na.html) · [版本源码](https://github.com/pandas-dev/pandas/blob/v2.2.3/pandas/core/reshape/merge.py)

<a id="withdrawal"></a>

## 报价被追溯撤回，旧差价还能继续用吗？

**解决什么业务问题？** 成交时有价可查，复核前收到一条追溯生效的暂停报价通知。若把空价行当脏数据丢掉，旧报价就会重新参与核价。若填零，差价可能被放大到整个成交单价。

**建议怎么使用？** 先核对上游合同。下面约定撤价从生效时点开始暂停同仓同 SKU 的报价。保留该事件，照常选择当前可见的最高优先级版本，然后判断它是否提供价格。如果只作废某条指定修订并允许回退，见[独立作废日志](#cancel-revision)。只收到普通报价可沿用[原回放](#receipt-cut)。[场景页](../../docs/scenarios/order-price-reconciliation.md#withdrawal)说明何时停止自动判差。

### 接收和复核

在订单行对账批次中调用 [reconcile.py](reconcile.py)。沿用前面的时间和主键，给报价表增加 `action` 列，调用时设置 `require_action=True`，避免字段映射丢失时误当普通定价。

| 输入 | 行为 |
| --- | --- |
| `SET` 配非负整数分 | 发布价格。零元也能匹配。成交快照减参考单价得到差额。 |
| `WITHDRAW` 配 `None` 或 `pd.NA` | 暂停报价。状态为 `WITHDRAWN`，参考价和差额为空。成交快照缺失另看 `snapshot_missing`。 |
| 撤价携带旧金额或 0、定价缺金额、动作不明或缺失 | 对已进入本批的记录拒绝整批，保留上一份核对结果。 |
| 整列没有 `action` | 仅兼容旧的纯定价输入。严格模式直接拒绝，即使当前批次恰好没有撤价。 |

两个视角均先限定生效时间不晚于下单时间。下单视角还要求当时已收到，复核视角要求截止时已收到。两者都按生效时间优先、同一生效时点取最高修订。**先选事件，再判断金额**。撤价本身不受普通报价的 30 秒有效期限制。即使超过 30 秒也不会恢复旧价。更晚生效的定价或同刻更高修订的定价可以重新提供价格，仍检查这笔定价自身的有效期。

输入金额用可空整数 `Int64`，或用 `object` 保存原始整数与空值。[CSV 示例](verify_withdrawal.py)的 `check_csv` 按字符串读取 SKU，明确只将分值列的空字段读为空，指定修订和分值为 `Int64`。不要先读成浮点再转回整数，丢失的精度无法恢复。示例只覆盖约定列和规范整数文本。

### 复现、判断与恢复

从仓库根目录按上文准备虚拟环境及[固定依赖](requirements.txt)。第一条运行[完整撤价验证](verify_withdrawal.py)，第二条打印两个复核截止点的逐行结果。

```sh
.venv/bin/python -B labs/pandas-effective-price-at-order/verify_withdrawal.py
PYTHONPATH=labs/pandas-effective-price-at-order .venv/bin/python -B - <<'PY'
from reconcile import reconcile
from verify_withdrawal import at, example

lines, events = example()
for second in (6, 7):
    batch = lines.loc[lines.ordered_at <= at(second)]
    rows = reconcile(batch, events, at(second), require_action=True)
    print(second, rows[["order_id", "line_id", "then_delta", "audit_status",
                        "audit_delta", "audit_revision", "audit_received_at"]].to_string(index=False))
PY
```

2026-12-19 在 macOS 26.5 arm64、Python 3.13.7、pandas 2.2.3、NumPy 2.2.6 实测。下表以北京时间 10:00:00 为第 0 秒，返回时间统一为 UTC。

| 事件或核对点 | 实际结果 |
| --- | --- |
| 第 0 秒东仓 1190 分，第 4 秒 O1 两行分别以 1190、1200 分成交 | 第 6 秒复核差额为 0 和 10 分。已提前收到的第 9 秒新价还不能用。 |
| 第 7 秒收到第 3 秒生效的撤价 | O1 两行下单差额不变，复核均为 `WITHDRAWN`。恰在接收时下单的 O2 两个视角都已撤价，另保留缺快照标记。 |
| 第 9 秒重新定价为 0 | O3 成交快照为 0，两个视角都是 `MATCH`。西仓 O4 仍匹配 990 分。 |
| 第 12 秒重复收到撤价 | 逆序输入、带重投重算和原结果逐列相等。首次接收仍为第 7 秒。 |
| 独立异常样例在第 17 秒收到错误事件 | 第 16 秒批次可重现。到第 17 秒，六组异常均整批拒绝，包括同版本定价与撤价冲突。移除错误输入后原批结果一致。 |
| 第 20 秒收到第 3 秒生效的更高修订，定价 1150 分 | O1 两行复核差额变为 40、50 分，O2 为 `NO_SNAPSHOT`。下单视角、第 9 秒零价和西仓结果均不变。 |

实测旧实现会忽略动作列，携带旧金额的撤价使 O1/a 误判 `MATCH`，携带 0 时误报差额 1190 分。现两种输入都被拒绝。独立逐行枚举 208 行、两个截止、两个视角，共 832 次核对。普通模式和 Python `-O` 输出一致。内存 CSV 的默认推断把 `000042` 读成 42，并将精度测试值 9007199254740993 读成 9007199254740992。指定列类型后保留原值，撤价和真实零价可区分。

并发补录时，先固定本次读取的订单行和事件版本。上游按原版本重投同一动作和金额只保留首次接收时间。同版本内容不一致时，隔离冲突，向来源核实并保留原始凭据。确保输入不再含冲突后再重跑，单独追加更高版本无法消除已存在的同版冲突。正常业务更正用新修订另出复核批次。脚本只返回 DataFrame。保留旧批次、暂停下游处理和发布新版本由接入方负责。这组单价回放未连接生产报价源，未测试并发发布、优惠分摊和实际退差。

参考 [pandas 2.2.3 CSV 字段类型与缺失值](https://pandas.pydata.org/pandas-docs/version/2.2.3/reference/api/pandas.read_csv.html)、[重复记录处理](https://pandas.pydata.org/pandas-docs/version/2.2.3/reference/api/pandas.DataFrame.drop_duplicates.html)和[官方时间匹配用例](https://github.com/pandas-dev/pandas/blob/v2.2.3/pandas/tests/reshape/merge/test_merge_asof.py)。

<a id="cancel-revision"></a>

## 只作废一条报价修订，历史订单该按哪一版复核？

**解决什么业务问题？** 东仓的 1190 分报价在第 2 秒修订为 1290 分。顾客第 4 秒按 1290 分下单，第 7 秒才收到作废第二版的通知。旧程序直接给报价增加 `cancelled_at` 会忽略这列，两个时点都报差 0。预先删掉第二版又会让两个时点都报差 100 分。两者都会误导复核。

**建议怎么使用？** 只有上游明确允许撤销一条指定修订、恢复其余有效记录时，才用[按版本作废](../../docs/scenarios/order-price-reconciliation.md#cancel-revision)。保留报价原件，另存不可变的作废接收日志。若通知要求整个仓款暂停报价，用 [WITHDRAW](#withdrawal)。不能确定目标或恢复规则时先查原始通知。

### 在对账批次接入

沿用[订单行和报价输入](#receipt-cut)，每条报价必须有 `action`。在 [reconcile](reconcile.py) 传 `cancellations=voids`，即使本批没有作废也传带列名的空表。本节单一价目表只含以下五列。[多张价目表](#price-book)另加 `price_book`，它也是版本键的一部分。

| 字段 | 约定 |
| --- | --- |
| `warehouse, sku, effective_at, revision` | 精确指向一条原始记录，可指向定价或暂停。生效时间是原记录的生效时点。修订号用整数，仓库与 SKU 用字符串。 |
| `cancelled_at` | 本系统实际获知作废的时点，不能早于目标首次接收。所有时间使用含完整日期和明确偏移的时间戳，精度至多纳秒。 |

先核对同版内容，再用 [pandas 一对一连接](https://pandas.pydata.org/pandas-docs/version/2.2.3/reference/api/pandas.merge.html)检查目标。作废永久生效，重投取首次接收。原报价重投不会恢复，重新定价必须发新版本。把 `cancelled_at` 附在报价表里会报错。

- 下单时只看当时已生效且已接收的事件。作废通知恰在下单时收到也算。最高版本可能降低，所以有作废时按下单时间扫描，按仓库和 SKU 用[优先队列](https://docs.python.org/3.13/library/heapq.html)选出尚未作废的最高优先级记录。
- 复核时只排除截至复核时点已作废的版本，再按原下单时点[向后匹配](https://pandas.pydata.org/pandas-docs/version/2.2.3/reference/api/pandas.merge_asof.html)。两个视角都先取最近的生效时间，再取该时点最高的有效修订，可能跳过多版。价龄从原生效时间算。落到暂停为 `WITHDRAWN`，过期为 `STALE`，没有剩余记录为 `NO_QUOTE`，均不算差额。
- `order_quote_cancelled_at` 是截至复核时已知的、下单视角所选版本的首次作废时间。它只能证明该版本何时作废。核查差价还要对照两边的生效时点、修订号和金额。

### 运行、核账与恢复

使用本页开头的独立虚拟环境，在根目录运行[实测脚本](verify_cancellation.py)，可直接查出作废前后的修订。

```sh
.venv/bin/python -B labs/pandas-effective-price-at-order/verify_cancellation.py
.venv/bin/python -B - <<'PY'
import sys
sys.path.insert(0, "labs/pandas-effective-price-at-order")
from reconcile import reconcile
from verify_cancellation import at, example

lines, events, voids = example()
for cut in (6, 7):
    row = reconcile(lines.head(1), events, at(cut), cancellations=voids).iloc[0]
    print(cut, row.then_revision, row.audit_revision, row.then_delta,
          row.audit_delta, row.order_quote_cancelled_at)
PY
```

2026-12-20 在 macOS 26.5 arm64、Python 3.13.7、pandas 2.2.3、NumPy 2.2.6 实测。样例以北京时间 2026-12-19 10:00:00 为起点，输出时间为 UTC。

```text
6 2 2 0 0 NaT
7 2 1 0 100 2026-12-19 02:00:07+00:00
```

C1 仍按 1290 分成交，复核参考价变为 1190 分。第 7 秒的 C2 两边都用 1190 分。西仓 C4 的同号修订仍为 990 分。东仓从第 9 秒起的新价 1490 分只匹配 C3。另验回退到暂停、零价、30 秒再过 1 纳秒、全部作废、乱序与重投。三个截止点、两个视角共 1368 次逐行核对，普通和 `-O` 运行输出一致。

缺作废接收时间就无法划分批次。截止内目标不明、通知早于原接收、同版冲突都会中止整批，不能靠作废掩盖冲突。十组错误输入均被拒绝，恢复干净输入后结果一致。并发补录时先固定订单、报价和作废日志的共同批次，核实原件后另出新批，保留旧结果。只验合成输入和真实 pandas 离线计算，不自动退差。未验上游日志完整性、撤回作废通知、并发发布或大表内存。

<a id="price-book"></a>

## 同仓同款分零售和会员两种价格，怎样避免核价时串价？

**解决什么业务问题？** 东仓商品 `001` 的零售价从第 0 秒起为 1190 分。第 2 秒起会员价为 990 分，第 4 秒零售单 P/1 却以 990 分成交。若忽略价目表，后生效的会员报价会让这行显示相符。修复前将两张表直接交给旧接口，实际得到 `MATCH`、差额 0。单独保留零售报价才得到 −200 分。

**建议怎么使用？** 把下单时采用的价目表标识保存在原行上。报价导入、撤价与作废通知也要保留同一套标识。在离线任务中按同一个复核截止重放各册。价格本来就只按仓和 SKU 区分时，保留[单一范围的接收时间回放](#receipt-cut)即可。

### 接入和失败处理

1. 在[原输入](#receipt-cut)上增加 `price_book` 列。订单行、报价，以及传入的[作废表](#cancel-revision)都要有，包括带表头的空表。标识使用非空字符串，原样匹配，`01` 与 `1` 分开。列结构整批检查，报价和作废行的标识值只校验截止内记录。无法确定接收时点的行仍会阻止复核。
2. 调用 [reconcile](reconcile.py) 时固定传 `require_price_book=True`。只要任一输入带该列就会自动按册隔离，部分漏列直接报错。若所有映射一起遗漏且没有传开关，仍走旧的单一范围路径，可能误判。含撤价的输入同时启用 `require_action=True`。连接、分组、版本去重和按单选择未作废报价都使用同一范围。
3. 同一仓、SKU、价目表、生效时点和修订号下，动作与金额都相同的重投取最早接收。跨册允许同号异价，同价也不能共用接收时间。作废仅指向该册的具体版本，无法定位就停批。回退不重算 30 秒有效期，也不跳过暂停记录。
4. 保持订单号和行号全批唯一。若上游按册拆批，先在全量清单检查唯一性，否则同一订单行可能在两批分别通过。并发补录时固定各输入版本，保留已核结果和原件，修正来源后另出新批。函数仅返回结果表。缺失价目表证据时不要以当前账号等级或其他册报价补齐。

### 运行与逐行核对

在仓库根使用本页开头的独立虚拟环境运行[混合价目表核价示例](verify_price_book.py)。带时区的样例时点沿用 [at](verify_replay.py)。差额单位为分，按成交快照减参考单价计算。

```sh
.venv/bin/python -B labs/pandas-effective-price-at-order/verify_price_book.py
.venv/bin/python -B - <<'PY'
import sys
sys.path.insert(0, "labs/pandas-effective-price-at-order")
from verify_price_book import at, example
from reconcile import reconcile

orders, prices = example()
out = reconcile(orders, prices, at(8), require_action=True, require_price_book=True)
print(out[["order_id", "line_id", "price_book", "then_delta", "audit_delta"]].to_string(index=False))
PY
```

2026-12-21 在 macOS 26.5 arm64、CPython 3.13.7、pandas 2.2.3、NumPy 2.2.6 实测。第二条命令的 P/1 行应为 `retail`、`-200`、`-200`。第一条命令含故意丢弃两侧标识、不启用严格模式的反例。

```text
P/1 discarded books: MATCH 0; retail: snapshot=990 then=1190 audit=1190 delta=-200/-200
same version and amount: retail received at 6, unavailable at order time 4
cut=7 retail v2 MATCH; member v2 void -> WITHDRAWN; partner NO_QUOTE
cut=10 retail delta=0/-100; member still WITHDRAWN; retry identical
PASS 11 invalid batches rejected
PASS 756 rows match separate books across two cuts, with and without voids
```

- 两册同版同价时，会员第 1 秒已收到，零售第 6 秒才收到。零售第 4 秒下单没有可见价，到第 6 秒复核才相符。
- 作废用另一组输入。零售和会员第 2 版各为 1290 和 990 分。第 7 秒收到会员版作废，回退到暂停，零售第 2 版保留。第 10 秒补到零售第 3 版 1390 分，零售下单差额仍为 0，复核差额为 −100 分。
- 两个截止、分别带或不带作废表，混批结果逐字段等于按册分跑的 756 行结果。普通与 Python `-O` 运行一致。只验合成输入和真实 pandas 运算。未接会员资格、渠道定价规则、跨册回退或自动退款。折后商品行另见 [MySQL 联调](../mysql-order-discount-allocation/README.md#price-book)。

[pandas 分组](https://pandas.pydata.org/pandas-docs/version/2.2.3/reference/api/pandas.DataFrame.groupby.html) · [按多列匹配时点](https://pandas.pydata.org/pandas-docs/version/2.2.3/reference/api/pandas.merge_asof.html) · [一对一合并检查](https://pandas.pydata.org/pandas-docs/version/2.2.3/reference/api/pandas.merge.html) · [2.2.3 合并实现](https://github.com/pandas-dev/pandas/blob/v2.2.3/pandas/core/reshape/merge.py) · [上游多列匹配用例](https://github.com/pandas-dev/pandas/blob/v2.2.3/pandas/tests/reshape/merge/test_merge_asof.py) · [返回订单核价场景](../../docs/scenarios/order-price-reconciliation.md#price-book)

<a id="tier-pricing"></a>

## 满十件的优惠取消后，核价为什么还显示相符？

**解决什么业务问题？** 零售表第 1 版规定每件 100 分，单行满 10 件则每件 80 分。第 2 版只剩 1 件起 100 分。若把每个门槛的最后一条记录拼在一起，旧的 10 件档就会残留。B 单在收到第 2 版时仍以每件 80 分卖出 10 件，这种查法会漏掉整行 200 分的差异。

**建议怎么使用？** 先选完整报价版本，再按原订单行数量取一个单价。适用于**每行独立、达到门槛后整行同价、每次整版替换**。若每件一个固定单价，直接用[原核价流程](#price-book)。若按订单合计件数、按区间分段累进，或按退款后保留数量重定价，需要对应合同和分摊规则。见[场景选择](../../docs/scenarios/order-price-reconciliation.md#tier-pricing)。

### 在离线对账批次接入

[reconcile_tiers](tier_pricing.py) 接收两张已封存的 DataFrame 和带时区的复核截止时刻。先统一币种和税费口径，比较优惠券抵扣前的成交单价。在本实验目录、依赖已装好的 Python 环境中可直接运行以下示例。

```python
import pandas as pd
from tier_pricing import reconcile_tiers

key = dict(warehouse="E", sku="001", price_book="retail")
old = dict(**key, effective_at="2026-12-23T10:00:00+08:00", revision=1,
           received_at="2026-12-23T10:00:00+08:00", action="SET",
           tier_count=2, tiers=[(1, 100), (10, 80)])
cut = "2026-12-23T10:00:08+08:00"
new = old | dict(revision=2, received_at=cut, tier_count=1, tiers=[(1, 100)])
line = dict(**key, order_id="B", line_id="1", ordered_at=cut, quantity=10, snapshot_cents=80)
out = reconcile_tiers(pd.DataFrame([line], dtype=object), pd.DataFrame([old, new], dtype=object), cut)
print(out[["order_id", "then_revision", "then_min_units", "then_cents", "then_delta"]].to_csv(index=False), end="")
```

应得到数据行 `B,2,1,100,-20`。订单号和行号联合唯一，编号保留原文。件数取下单时原行的正整数，不把同款两行合并。金额按非负整数分传入，缺成交快照传 `None` 或 `pd.NA`。含空值时显式保留整数类型，避免先转浮点再补救。

1. 报价按仓、SKU、原价目表、生效时刻和正整数修订号标识。每个 `SET` 带完整非空的 `[(起订件数, 单价分), ...]`，`tier_count` 应取自原报文的声明，不能从剩余行数重算。先按接收截止过滤，再核对数量、类型和唯一正整数门槛。整款暂停用 `WITHDRAW`、0 档和空列表。只删除 10 件档时仍发 `SET`。
2. 复用 [pandas 双时点回放](reconcile.py) 的 `merge_asof`，下单列和复核列都只看下单时已生效的版本，分别限定下单和复核时已收到。优先生效时间，再取最高修订。按已排序起点用 `searchsorted(side="right") - 1` 找不大于件数的最大起点，负下标代表无适用档。成交快照减参考价得到每件差额，整行相乘用 Python 整数。
3. 保留 `then_`、`audit_` 两组版本、接收时间、起订量、单价、差额和状态。低于所有门槛记 `NO_TIER`，无报价、暂停、超过生效后 30 秒也都不算差额。明确的零价有效。缺成交快照时仍保留可用的参考单价和 `snapshot_missing` 标记。
4. 同版仅重排时保留首次接收。同版内容冲突即使涉及未命中档也拒绝整批。并发导入先冻结订单和报价的同批副本。遇缺档、冲突时回查原件，核对完整版本和首次接收记录后重新封存并复跑，保留旧批结果。若声明和明细一起漏改，或整版未交，需外部交付清单证明完整性。脚本只生成差异供核查，不改订单、不补扣。

### 运行和证据

在仓库根目录的新 Python 3.13 虚拟环境中运行[核对脚本](verify_tiers.py)。

```sh
python3 -m pip install -r labs/pandas-effective-price-at-order/requirements.txt
python3 -B labs/pandas-effective-price-at-order/verify_tiers.py
```

2026-12-23，macOS 26.5 arm64、CPython 3.13.7，本机隔离安装[固定依赖](requirements.txt)。以下为合成订单和报价的本机输出。

```text
CHECK A qty=10 cut7=80 cut8=80/100 delta=0/-20
CHECK B stale-by-minimum=80 selected=100 unit_delta=-20 line_delta=-200
CHECK C split=6+4 prices=100/100 D member=70
CHECK raised minimum=12 qty=10 A audit=NO_TIER B then=NO_TIER
CHECK reordered replay=identical conflicting unused tier=blocked clean retry=identical
CHECK NO_QUOTE NO_TIER MATCH NO_SNAPSHOT MATCH STALE WITHDRAWN MATCH
CHECK int64=exact invalid inputs=10 blocked
PASS pandas=2.2.3 numpy=2.2.6 linear comparisons=640
```

A 单第 4 秒下单，复核到第 7 秒仍为 80 分。第 8 秒收到追溯修订，复核价变为 100 分，当时的 80 分仍相符。B 单恰在第 8 秒下单，两个视角都差 −20 分。C 单两行各自不足 10 件。另把最低门槛提至 12 件，十件单不再有参考价。边界行依次覆盖未生效、起订不足、零价、缺快照、恰好 30 秒、超 1 微秒、暂停和恢复。另用 160 行 × 2 个截止 × 2 个视角逐行扫描核对。未接真实报价源、支付系统或并发发布，未验证指定修订作废与阶梯价组合。

[pandas 2.2.3 版本](https://raw.githubusercontent.com/pandas-dev/pandas/v2.2.3/doc/source/whatsnew/v2.2.3.rst) · [按时点查找](https://pandas.pydata.org/pandas-docs/version/2.2.3/reference/api/pandas.merge_asof.html) · [分档查找](https://pandas.pydata.org/pandas-docs/version/2.2.3/reference/api/pandas.Index.searchsorted.html) · [按时点查找测试](https://raw.githubusercontent.com/pandas-dev/pandas/v2.2.3/pandas/tests/reshape/merge/test_merge_asof.py) · [右侧插入示例](https://pandas.pydata.org/pandas-docs/version/2.2.3/reference/api/pandas.Series.searchsorted.html)

<a id="payment-lines"></a>

## 一行收到两笔钱，怎样识别渠道间相抵的差额？

**解决什么业务问题？** [组合支付案例](../../docs/scenarios/order-price-reconciliation.md#payment-lines)中，逐行实收都正确，卡和钱包却在两行互相抵消了差额。

**建议怎么使用？** 在对账任务中将下单快照、报价历史、已定稿行和同一批独立凭据交给 [audit_payments](payment_lines.py)。沿用 [audit_discounted](discount_audit.py) 核对原单价、数量、优惠和整行应付。预期归行金额来自结算约定，实际分录来自独立账务流水。不要从一份复制生成另一份。

### 接入时保留哪些信息

在 [evidence() 和 verify()](verify_payment_lines.py) 中可查看完整字段和调用。传入 `Seal(batch_id, "SEALED", payments, cells, entries)`，后三项是来源声明的去重后收款数、计划项数和分录数。三张表均需 `batch_id, currency, channel, merchant, payment_id, order_id`，另加下列字段。标识按原始字符串读取并保留前导零，金额用非负整数分，限同一批 CNY 商品款。

| 表 | 另加字段 | 约束 |
| --- | --- | --- |
| payments | status, received_cents | 渠道、商户、支付号唯一确定一笔正额 SUCCESS 收款，只属一单 |
| plan | line_id, planned_cents | 每笔收款在每个约定订单行一项，逐笔合计等于回执，逐行合计等于定稿应付 |
| entries | line_id, entry_id, entry_cents | 渠道、商户、分录号唯一。按支付及订单行汇总，逐笔合计等于回执，归行范围与计划一致 |

同键同载荷重投只计一次。同号异值、跨单、混批、待付款、缺行或声明数不符均抛出 `ValueError`。约定为零的项也要明确记零。卡和钱包的支付号同为 `007` 可并存。卡的第 3 行有两条不同的 25 分分录，第一条重送一次，8 条原始记录去重后共 7 条，这一行卡付 50 分。

保存批次和两张结果表。按订单行看 `paid_delta`（实际入账减定稿应付），再按支付和订单行看 `assignment_delta`（实际分配减计划）。上游封账有误先保留原件，核实后另封新批。计数与键匹配无法证明来源本身完整可信。无独立凭据时保留未知。本例不处理运费、撤销、退款、负数冲正和跨单合付。

### 复核结果

按本页开头准备独立环境，从仓库根运行 `python3 -B labs/pandas-effective-price-at-order/verify_payment_lines.py`。2026-12-22 在 macOS 26.5 arm64、CPython 3.13.7、pandas 2.2.3、NumPy 2.2.6 用合成输入实测，普通模式与 `-O` 均通过。

```text
B1 receipts=100/97 lines=50/50/97 delta=0/0/0; card=-1/+1/0 wallet=+1/-1/0
B2 corrected; shuffled replays stable; missing, conflicting and unsealed evidence rejected
```

另验报价晚到时 `audit_delta` 变为 −10、−10、0，分配差不变。调换输入顺序或重复导出不改变报告。仅删去实际零额分录而保留计划，即使相应减少分录声明数仍会失败。两边同时漏项另看[逐笔覆盖检查](#full-payment-lines)。并发更正见 [MySQL 快照实测](../mysql-order-discount-allocation/README.md#payment-snapshot)。

官方参考包括 [整行去重](https://pandas.pydata.org/pandas-docs/version/2.2.3/reference/api/pandas.DataFrame.drop_duplicates.html)和[外连接的键唯一性检查与来源标记](https://pandas.pydata.org/pandas-docs/version/2.2.3/reference/api/pandas.DataFrame.merge.html)。先拒绝空键，再合并核对。

<a id="full-payment-lines"></a>
## 每笔收款都要列全商品行，计划和分录却一起漏了零分项

[组合支付复核](../../docs/scenarios/order-price-reconciliation.md#full-payment-lines)中，卡和钱包合付 197 分。原单有三行，卡分配 50、0、50 分，钱包分配 0、50、47 分。如果两份导出都漏掉卡在第二行的 0 分，同时封存数按实际导出减少，合计与双方键集合仍然相符。

**建议怎么使用？** 合同要求每笔收款列全本单所有商品行时，在财务复核任务调用 [audit_payments](payment_lines.py) 时加 `require_all_lines=True`。默认模式只要求两侧列出的分配项一致，适合按约定只列部分行的场景。若支付工具只能付指定商品，必须另查独立的适用清单，不能推断缺项应为零。

1. 沿用上方同批收款、计划、分录和定稿行输入。按分录号去重后再按支付和行汇总，核对支付归属、商品行集合和金额。
2. 在每个支付行组合已唯一且没有单外行的前提下，用 pandas 分别统计每单行数与每笔收款覆盖的行数。逐笔比较，无需构造全批交叉表。两单分别有 3 行和 1 行，对应 2 笔和 1 笔收款时应有 7 项。
3. 缺项抛出 `ValueError: missing payment-line assignment`。暂停该批复核，保留原证据，查源后按更正批重新封存。禁止直接补零或自动扣款。核对为只读，不能保证并发导出的一致性。

### 运行和核对

在独立 Python 环境从仓库根目录执行[对照脚本](verify_payment_lines.py)。

```sh
python3 -m pip install -r labs/pandas-effective-price-at-order/requirements.txt
python3 -B labs/pandas-effective-price-at-order/verify_payment_lines.py
python3 -B -O labs/pandas-effective-price-at-order/verify_payment_lines.py
```

2026-12-24，macOS 26.5 arm64、CPython 3.13.7、pandas 2.2.3、NumPy 2.2.6。两种模式均得到以下输出。

```text
B0 sparse: 5 cells, all totals match despite missing card line 2
B0 full: rejected 5/6; explicit zero restored, replay stable
full: two orders, 2x3 + 1x1 = 7 assignments
```

同一组合的多笔分录和重复导出没有增加覆盖数。只验证合成表离线计算，未接真实渠道或并发数据库。若收款本身整笔缺失且来源也没登记，仍需独立收款凭据。[分组计数](https://pandas.pydata.org/pandas-docs/version/2.2.3/reference/api/pandas.core.groupby.DataFrameGroupBy.size.html) · [连接校验](https://pandas.pydata.org/pandas-docs/version/2.2.3/reference/api/pandas.DataFrame.merge.html) · [分组实现](https://raw.githubusercontent.com/pandas-dev/pandas/v2.2.3/pandas/core/groupby/groupby.py)

<a id="raw-clock"></a>

## 下单前后只差一瞬，怎样避免把晚到报价提前？

在[订单行历史核价](../../docs/scenarios/order-price-reconciliation.md#raw-clock)入口保留原始字符串，构造 DataFrame 时用 object 或字符串列。不要先调用 to_datetime 再检查。[时间解析](reconcile.py)接受完整年月日、T 或空格、时分秒、可选 1 到 9 位小数及 Z 或 ±HH:MM、±HHMM 偏移。已转为带时区对象时，调用方负责保证转换无损。

下单时间是 `2026-12-19T10:00:04+08:00`。旧版误将 `2026-12-19T10:00:04.0000000001+08:00` 的接收时间截到同刻，三行参考价均为 1290。现在拒绝超精度的接收、生效、下单和复核截止文本，也拒绝缺日期及偏移分钟为 60 的输入。向来源确认后重交，不能自行舍入。合法同刻按已经收到处理。

从仓库根在独立虚拟环境运行[边界用例](verify_clock.py)和[原回放](verify_replay.py)。

```sh
python3 -m pip install -r labs/pandas-effective-price-at-order/requirements.txt
python3 -B labs/pandas-effective-price-at-order/verify_clock.py
python3 -B labs/pandas-effective-price-at-order/verify_replay.py
```

2026-12-26，macOS 26.5 arm64、Python 3.13.7、pandas 2.2.3、NumPy 2.2.6。两轮边界输出一致，原七个 verify 脚本均通过，包括回放的 1056 次独立比对。仅验证离线计算，未测并发写入、生产日志和资金调整。

```text
rejected=6; late 1ns: then=1190 audit=1290; equal: then=1290; replay stable
```

[pandas 日期转换](https://pandas.pydata.org/docs/reference/api/pandas.to_datetime.html) · [2.2.3 时间戳实现](https://raw.githubusercontent.com/pandas-dev/pandas/v2.2.3/pandas/_libs/tslibs/timestamps.pyx) · [上游用例](https://raw.githubusercontent.com/pandas-dev/pandas/v2.2.3/pandas/tests/scalar/timestamp/test_constructors.py)

<a id="receipt-csv"></a>

## 收款 CSV 的支付号变成数值或缺失，怎样重新核对组合支付？

[订单行对账](../../docs/scenarios/order-price-reconciliation.md#receipt-csv)要保留原始支付号。示例渠道允许字面值 NA，且 007 与 7 是不同编号。默认 read_csv 会在这组数据上把前者当缺失、后者中的 007 当数值。若只需固定文本类型，可显式指定 dtype 和 keep_default_na=False 并另外校验结构。这里在构造 DataFrame 前就检查每行宽度和分值，便于整批拒绝。

在财务批处理接入 [read_receipts(path)](payment_lines.py)。只接受本地 UTF-8 文件，可带 BOM。固定表头、顺序和示例数据如下。

~~~csv
batch_id,currency,channel,merchant,payment_id,order_id,status,received_cents
B1,CNY,card,shop,007,1,SUCCESS,100
B1,CNY,wallet,shop,NA,1,SUCCESS,97
B1,CNY,card,shop,007,1,SUCCESS,100
~~~

1. 标识非空，不含首尾空白、换行、双引号或 NUL。金额是无前导零的 ASCII 正整数分，上限十亿分。保留所有重投记录。表头不符、行宽错误或分值不合规时停止，保留原文件，要求重新交付。
2. 按[收款证据约定](#payment-lines)，把返回表作为 payments 传入 audit_payments。必须同时检查来源声明的封账数量、批次、币种、状态及归属。文件解析成功本身不能证明收款成功。
3. 本例每笔支付必须覆盖每行，启用 require_all_lines=True。相同记录重送一次仍算两笔收款。同号异额、缺一笔或把 007 换成 7 均拒绝。只读重跑，发现差异回查分录，不自动调账。更正另封新批。

用本页开头的 Python 3.13 独立环境及[固定依赖](requirements.txt)，从仓库根运行[核对示例](verify_payment_lines.py)。

~~~sh
python3 -B labs/pandas-effective-price-at-order/verify_payment_lines.py
python3 -B -O labs/pandas-effective-price-at-order/verify_payment_lines.py
~~~

2026-12-27，macOS 26.5 arm64、CPython 3.13.7、pandas 2.2.3、NumPy 2.2.6。两次均从临时文件读入合成渠道记录，得到

    CSV inferred=7/missing preserved=007/NA rows=3 receipts=2 replay=same
    CSV line_delta=0/0/0 crossed=4 wrong_id/conflict/missing=rejected

卡和钱包在前两行各相差一分，方向相反，行总额无法暴露差异。另验乱序去重后结果不变。仅适用于可装入内存的单批商品款，未接真实渠道、验真服务或退款流程。

[pandas CSV 参数](https://pandas.pydata.org/pandas-docs/version/2.2/reference/api/pandas.read_csv.html) · [pandas 缺失值用例](https://raw.githubusercontent.com/pandas-dev/pandas/v2.2.3/pandas/tests/io/parser/test_na_values.py) · [Python CSV 文档](https://raw.githubusercontent.com/python/cpython/v3.13.7/Doc/library/csv.rst) · [Python CSV 测试](https://raw.githubusercontent.com/python/cpython/v3.13.7/Lib/test/test_csv.py)

<a id="receipt-parts"></a>
## 组合支付对账时，怎样区分少一份文件和同一份重发？

[订单行核账](../../docs/scenarios/order-price-reconciliation.md#receipt-parts)中，独立封账的两份 CSV 都应到齐。即使少的那份只包含重复付款，交付仍不完整。若渠道承诺单文件，用上节的单文件入口即可。

1. 渠道按批次独立提供不可变清单，每项是文件名和原始字节的 SHA-256 小写十六进制摘要。接收端把每次交付保存到不同目录，保留原文件名和原字节，限制为受控暂存区内的小文件。不要用收到的文件生成期望摘要。
2. 在对账任务用 [read_parts](payment_lines.py) 读取固定批次的所有到件路径。逐份校验后用同一份字节解析，避免校验后重新打开文件。沿用单文件表头和字段限制。每份至少一行。同名重投也逐次校验，通过后只拼一次。跨文件的重复行交给业务核对，不能按金额提前去重。
3. 把返回表传给原有 audit_payments，继续检查封账数、订单归属及分配。缺件等补传，再对整个批次重跑。多件、错批和内容冲突先隔离复核。示例只读，不自动调账。并发到件须由上游先冻结目录清单。未验来源认证、并发落地、超大文件或渠道接口。

~~~python
payments = read_parts(seal.batch_id, manifest, deliveries)
lines, cells = audit_payments(sale, prices, cutoff, frozen, seal=seal,
                              payments=payments, plan=plan, entries=entries,
                              require_all_lines=True)
~~~

从仓库根在独立环境运行[完整样例](verify_payment_lines.py)。

~~~sh
python3 -m pip install -r labs/pandas-effective-price-at-order/requirements.txt
python3 -B labs/pandas-effective-price-at-order/verify_payment_lines.py
python3 -B -O labs/pandas-effective-price-at-order/verify_payment_lines.py
~~~

2026-12-29，macOS 26.5 arm64、Python 3.13.7、pandas 2.2.3、NumPy 2.2.6。两种模式均在临时目录读写真实 CSV。先核实首份单独可通过业务核对，再检查缺第二份、额外文件、重名清单、错批及同名异额重发。补齐并乱序重发后与单文件逐行一致。关键输出如下。

~~~text
parts missing/extra/duplicate_manifest/wrong_batch/changed_retry=rejected
parts restored=2 deliveries=3 rows=3 payments=2
CSV inferred=7/missing preserved=007/NA rows=3 receipts=2 replay=same
CSV line_delta=0/0/0 crossed=4 wrong_id/conflict/missing=rejected
~~~

[Python 文件摘要](https://raw.githubusercontent.com/python/cpython/v3.13.7/Doc/library/hashlib.rst) · [CSV 测试](https://raw.githubusercontent.com/python/cpython/v3.13.7/Lib/test/test_csv.py) · [pandas 拼接测试](https://raw.githubusercontent.com/pandas-dev/pandas/v2.2.3/pandas/tests/reshape/concat/test_concat.py) · [concat 示例](https://pandas.pydata.org/pandas-docs/version/2.2/reference/api/pandas.concat.html)

<a id="reinstate"></a>
## 作废通知发错后，怎样恢复报价并保留历史？

**解决什么业务问题？** 供应商撤销了作废通知，核价人员既要解释作废期间的成交，也要按当前已知资料复查。删除原记录会让两次核价都套用恢复后的价格。

**建议怎么使用？** 当来源能证明原版本和两次首次获知时间时，在离线核价任务固定同批输入，使用 [reconcile](reconcile.py) 的可选参数。每个修订只允许一个作废区间。永久作废可继续省略 restorations。

1. 在 [示例](verify_reinstatement.py) 中，`voids` 按仓、SKU、生效时刻、修订号和 `cancelled_at` 定位作废通知。`undo = voids.assign(restored_at=at(8))` 表示第 8 秒收到撤销通知。时间必须带时区。多价目表时四表都带 price_book 并启用 require_price_book。
2. 调用 `reconcile(lines, events, at(9), cancellations=voids, restorations=undo)`。下单时点从作废起排除原版本，到恢复时重新按原优先级参选。复核按截止时已知的恢复记录选价，仍限制生效时间。恢复不会刷新原报价年龄。
3. 按订单和行号核对 then_cents、audit_cents 与 audit_delta。order_quote_restored_at 记录下单选中的版本在复核截止前已知的恢复时刻。完全相同的重投可重跑。错册、错作废时刻、恢复不晚于作废或同版多个区间中止整批，核对来源后另出更正批，保留旧结果。

在独立 Python 环境从仓库根执行：

```sh
python3 -m pip install -r labs/pandas-effective-price-at-order/requirements.txt
python3 -B labs/pandas-effective-price-at-order/verify_reinstatement.py
python3 -B labs/pandas-effective-price-at-order/verify_cancellation.py
```

2026-12-30，macOS 26.5 arm64、Python 3.13.7、pandas 2.2.3、NumPy 2.2.6。第一条验证脚本两次输出一致，四单分别在第 4、7、8、9 秒成交。

```text
void at 7, restore at 8: checkout=1290/1190/1290/1490 review=1290/1290/1290/1490
delete void control: B checkout=1290 instead of 1190, correct review delta=-100
invalid reversals, repeated void and wrong book rejected, duplicate and old cut unchanged
```

第 7 秒截止的旧批再次计算仍为两行 1190 分，恢复消息不会提前出现。仅验证合成输入下的单价回放，未覆盖多次撤销、真实接收日志或并发发布。折扣和收款核对见[恢复后的组合支付](#restore-payments)。参考 [pandas 时序匹配](https://pandas.pydata.org/pandas-docs/version/2.2/reference/api/pandas.merge_asof.html)及[对应版本测试](https://github.com/pandas-dev/pandas/blob/v2.2.3/pandas/tests/reshape/merge/test_merge_asof.py)。

<a id="restore-payments"></a>
## 报价恢复后，为什么实付金额仍然对得上？

**解决什么业务问题？** 第 4 秒按 51 分成交的两行商品，第 7 秒收到 61 分修订，第 8 秒作废，第 9 秒撤销作废。原优惠与收款没有变化，事后参考单价却变了。

**建议怎么使用？** 对冻结优惠的人民币订单，渠道封批后将同一时间范围的两份通知传给[收款核对入口](payment_lines.py)。它经过[原分摊校验](discount_audit.py)调用[核价函数](reconcile.py)。若来源可能撤销作废却没有完整日志，暂停发布核价结果。省略恢复参数表示按永久作废处理。

1. 在 [check_restored_quotes](verify_payment_lines.py) 里，传入 `cancellations=voids, restorations=undo, require_all_lines=True`。本例要求每笔收款覆盖全部订单行，包括显式零。按原版本和首次作废时间对应恢复记录，错配或缺作废表时整批拒绝。
2. 看 `then_delta` 和 `audit_delta` 分辨下单时与复核时的单价差。保持冻结的券和活动分摊不变，用 `paid_delta` 看行实付，用 `assignment_delta` 查到每笔款的每行分录。单价差不能直接当退款金额。
3. 原批保留。渠道确认错记后另出 B2 更正分录，重新核实独立计划与实收。重复投递相同恢复记录不改变报告。重跑第 8 秒旧批不提前看到恢复。

在独立 Python 环境从仓库根运行：

```sh
python3 -m pip install -r labs/pandas-effective-price-at-order/requirements.txt
python3 -B labs/pandas-effective-price-at-order/verify_payment_lines.py
python3 -B -O labs/pandas-effective-price-at-order/verify_payment_lines.py
```

2026-12-30，macOS 26.5 arm64、Python 3.13.7、pandas 2.2.3、NumPy 2.2.6。正常和优化模式关键输出相同，金额单位为分。

```text
restore omitted=0/0/0 supplied=-10/-10/0 checkout=0/0/0
frozen net=50/50/97 paid_delta=0/0/0 crossed=4
B2 crossed=0 unit_delta=-10/-10/0 invalid links rejected, replay unchanged
```

银行卡 100 分、钱包 97 分，三行净额合计 197 分。B2 消除了四处渠道分配差，复核单价差仍为 −10、−10、0。只验合成数据的本地计算，未接真实支付渠道或执行退款。参考 [pandas 合并基数检查](https://pandas.pydata.org/pandas-docs/version/2.2/reference/api/pandas.DataFrame.merge.html)。
