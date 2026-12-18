# pandas merge_asof：订单对账只能取当时已生效的价格

**解决什么问题：** 报价每隔几秒变化。订单在 10:00:04 提交，上一报价是 1190 分，10:00:05 有新价 1490 分。按“时间最近”连接会把尚未生效的新价补给历史订单。

**建议怎么使用？** 若允许晚到或追溯改价，先看[按接收时点回放](#receipt-cut)。只核对给定报价表里的已生效价格时，先统一时区和主键类型，按订单时间、报价生效时间分别全表升序，不能把仓库列放在时间前面排序。用 `by=["warehouse", "sku"]` 隔离报价范围，`direction="backward"` 只取当时或之前，`tolerance=pd.Timedelta("30s")` 限制报价有效年龄。同仓同 SKU 同一生效时间有多个修订时，先按约定版本去重；找不到有效报价保留未知并送对账，别补 0 或借用别仓。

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
| 报价 | `effective_at` 起生效，`received_at` 是该计价系统实际可读的时点，`revision` 为从 1 起的整数，`cents` 为整数分。 |
| 共用 | `warehouse, sku` 为非空字符串，保留前导零。时间带明确偏移，程序统一为 UTC。所有金额为非负整数，不接受浮点价。 |

1. 拒绝重复订单行、晚于复核截止的订单和没有可信时间的输入。报价先按接收时点截到本批，截止点本身计入。相同仓、SKU、生效时点和修订号只能对应一个金额。同价重投取首次接收时间，异价中止整批。缺接收时间时无法判定应归属哪批。
2. 给报价按生效时点、修订号升序编号。下单视角按生效与接收中较晚的时点排列。每仓每 SKU 用累计最大编号保留至当时为止优先级最高的报价。迟到的旧生效价不能覆盖更新的生效价，即使旧价修订号较高。复核视角已按截止过滤，直接按生效时间排列。
3. 两次 `merge_asof` 都按下单时点向后查找，允许时间相等。再按**下单时间减生效时间**判断是否超过 30 秒。在接收时间轴上直接套 30 秒容差会让晚到报价续期。这里假定新生效价替代旧价，所有报价共用同一有效年龄。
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

重复计算不写源数据。源端并发补录要保留不可变输入和真实接收日志，纠错应以新修订进入新批次。仅固定复核时间无法防止覆盖旧记录。结果只供核查，不执行补扣、退差或回填。未验证直接连接源库、撤价、促销叠加、实时流处理或大批量内存消耗。

[pandas 2.2.3 合并示例](https://pandas.pydata.org/pandas-docs/version/2.2.3/user_guide/merging.html) · [分组累计最大值](https://pandas.pydata.org/pandas-docs/version/2.2.3/reference/api/pandas.core.groupby.DataFrameGroupBy.cummax.html) · [可空整数](https://pandas.pydata.org/pandas-docs/version/2.2.3/user_guide/integer_na.html) · [版本源码](https://github.com/pandas-dev/pandas/blob/v2.2.3/pandas/core/reshape/merge.py)
