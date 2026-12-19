# pandas merge_asof：订单对账只能取当时已生效的价格

**解决什么问题：** 报价每隔几秒变化。订单在 10:00:04 提交，上一报价是 1190 分，10:00:05 有新价 1490 分。按“时间最近”连接会把尚未生效的新价补给历史订单。

**建议怎么使用？** 若上游允许暂停报价，先看[撤价和恢复](#withdrawal)。若只允许晚到或追溯改价，先看[按接收时点回放](#receipt-cut)。只核对给定报价表里的已生效价格时，先统一时区和主键类型，按订单时间、报价生效时间分别全表升序，不能把仓库列放在时间前面排序。用 `by=["warehouse", "sku"]` 隔离报价范围，`direction="backward"` 只取当时或之前，`tolerance=pd.Timedelta("30s")` 限制报价有效年龄。同仓同 SKU 同一生效时间有多个修订时，先按约定版本去重；找不到有效报价保留未知并送对账，别补 0 或借用别仓。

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

在离线对账服务使用 [reconcile.py](reconcile.py)。入口接收两个 pandas DataFrame 和一个带时区的复核时点。以单一来源、币种、商品单价口径和已封存批次为前提，测试数据构造见 [example](verify_replay.py)。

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

**建议怎么使用？** 先核对上游合同。下面约定撤价从生效时点开始暂停同仓同 SKU 的报价。保留该事件，照常选择当前可见的最高优先级版本，然后判断它是否提供价格。如果上游要作废一条指定修订并恢复上一版，需另定义回退规则。只收到普通报价可沿用[原回放](#receipt-cut)。[场景页](../../docs/scenarios/order-price-reconciliation.md#withdrawal)说明何时停止自动判差。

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

并发补录时，先固定本次读取的订单行和事件版本。上游按原版本重投同一动作和金额只保留首次接收时间。同版本内容不一致时，隔离冲突，向来源核实并保留原始凭据。确保输入不再含冲突后再重跑，单独追加更高版本无法消除已存在的同版冲突。正常业务更正用新修订另出复核批次。脚本只返回 DataFrame。保留旧批次、暂停下游处理和发布新版本由接入方负责。未连接生产报价源，未测试并发发布、优惠分摊和实际退差。

参考 [pandas 2.2.3 CSV 字段类型与缺失值](https://pandas.pydata.org/pandas-docs/version/2.2.3/reference/api/pandas.read_csv.html)、[重复记录处理](https://pandas.pydata.org/pandas-docs/version/2.2.3/reference/api/pandas.DataFrame.drop_duplicates.html)和[官方时间匹配用例](https://github.com/pandas-dev/pandas/blob/v2.2.3/pandas/tests/reshape/merge/test_merge_asof.py)。
