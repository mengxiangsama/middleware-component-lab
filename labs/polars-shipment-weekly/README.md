# Polars + Python 按北京时间汇总各仓发货运费

发货服务按批次导出 CSV，时间戳统一用 UTC。仓库周报按北京时间的周一划周，因此 UTC 周日 16:00 对应北京时间的下周一 00:00。Python 明确报表区间，Polars 用同一个延迟查询扫描多份导出，按北京时间和仓库统计已发货单数及运费。

仓号含前导零时，先核对[仓号分组与重算](#weekly-warehouse)。

批次可能重叠时，改用[跨批验票](#weekly-overlap)。

## 怎样接入

1. 固定导出字段。本例每行一笔发货单，包含仓库、状态、UTC 发货时间和以分记录的运费。用 `scan_csv("shipments-*.csv")` 读取文件集合，返回 `LazyFrame`。
2. [周报查询](weekly_freight.py) 先挑出 `SHIPPED` 订单，再把北京时间起止日的零点换成 UTC，筛选左闭右开的区间 `[开始日, 结束日)`。
3. 把筛选后的时间转成 `Asia/Shanghai`，用 `dt.truncate("1w")` 得到北京时间周一，按周一和仓库分组。运费列用整数分求和，报表端最后调用 `collect()` 取得结果。

## 运行验证

使用 Python 3.11+。在仓库根目录运行。依赖安装在临时虚拟环境，测试扫描仓库里的两份 [CSV 导出样例](fixtures)。

```bash
(
    set -e
    work_dir=$(mktemp -d)
    trap 'rm -r "$work_dir"' EXIT
    python3 -m venv "$work_dir/venv"
    "$work_dir/venv/bin/python" -m pip install --no-cache-dir -r labs/polars-shipment-weekly/requirements.txt
    "$work_dir/venv/bin/python" -B -m unittest discover -s labs/polars-shipment-weekly -v
)
```

实测区间为北京时间 2026-11-23 00:00 至 2026-12-07 00:00。UTC 2026-11-29 15:59:59 的发货归到 11 月 23 日这一周，晚 1 秒的发货归到 11 月 30 日这一周。区间开始零点的发货纳入统计，结束零点和已取消订单排除。

| 北京时间周一 | 仓库 | 发货单数 | 运费（分） |
| --- | --- | ---: | ---: |
| 2026-11-23 | EAST | 2 | 1399 |
| 2026-11-23 | WEST | 1 | 350 |
| 2026-11-30 | EAST | 1 | 500 |
| 2026-11-30 | WEST | 2 | 2350 |

测试核对优化计划中的 CSV 扫描节点。状态筛选下推到扫描阶段，6 个源字段只读取其中 4 个。发货时间解析和时区分组由扫描后的表达式完成。

## 官方资料

- [Python Polars 2.2.0](https://github.com/pola-rs/polars/releases/tag/py-2.2.0) · [Polars 延迟查询优化](https://docs.pola.rs/user-guide/lazy/optimizations/)
- [scan_csv](https://docs.pola.rs/api/python/stable/reference/api/polars.scan_csv.html) · [时区转换](https://docs.pola.rs/api/python/stable/reference/expressions/api/polars.Expr.dt.convert_time_zone.html) · [周起点计算](https://docs.pola.rs/api/python/stable/reference/expressions/api/polars.Expr.dt.truncate.html)

<a id="weekly-warehouse"></a>

## 发货总运费对得上，为什么分仓少一行？

**建议在 CSV 扫描时就保留仓号原文。** 若 01 和 1 代表不同仓，[周报查询](weekly_freight.py)必须在 `scan_csv` 的 `schema_overrides` 中设置 `"warehouse": pl.String`。若先推断为整数，再转文本就只剩 1。若上游导出已经去零，停发并取回带原始仓号的导出，不能猜测补零位数。[选型与逐票核对](../../docs/scenarios/shipment-reconciliation-freshness.md#weekly-warehouse)

报表任务只读已封存的同一商家、同一币种文件，每票一行，要求仓号、发货时间和整数分完整。按上面的临时环境命令运行 [unittest](test_weekly_freight.py)，核对 `test_numeric_warehouse_codes_are_identifiers`。三份 CSV 都在 UTC 周日 2026-11-29 16:00:00 发货，属于北京时间 11 月 30 日周。输出依次为仓号、单数和分。

```text
修复前  warehouse weekly: [(1, 3, 800)]
修复后  warehouse weekly: [('01', 2, 350), ('1', 1, 450)]
```

2026-12-26，macOS 26.5 arm64、Python 3.13.7、Polars 2.2.0。旧查询复现合仓，修复后两轮各三项通过，含跨周边界、取消单排除和扫描计划。对同一批文件重复执行 `collect()` 结果一致。重算时应核准批次后替换错误周报，禁止累加。默认模式下输入文件重叠会重复计费，查询不负责查重、空值校验或竞争发布，未联调线上报表。

[官方发布记录](https://api.github.com/repos/pola-rs/polars/releases/tags/py-2.2.0) · [CSV 扫描示例](https://docs.pola.rs/user-guide/io/csv/)

<a id="weekly-overlap"></a>

## 重导一段发货记录，周报如何避免重复计费？

**建议在报表任务读取同一业务快照时启用跨批验票。** 要求单商家、单币种、每个发货单号唯一、一票一行。分批文件必须已封存，字段齐全且状态和时间格式已规范。多行收费或事件流见[方案区别](../../docs/scenarios/shipment-reconciliation-freshness.md#weekly-overlap)。

在 [weekly_freight.py](weekly_freight.py) 所在目录，用页首的 Python 环境及样例可调用：

```python
from datetime import date
from weekly_freight import weekly_warehouse_freight

print(weekly_warehouse_freight(
    "fixtures/shipments-*.csv", date(2026, 11, 23), date(2026, 12, 7),
    overlapping=True,
).collect())
```

原样例无重复，应得到页首四组。新模式在函数返回前把单号、仓号、状态、UTC 发货时间和整数分读入内存，拒绝缺值、空白字段和首尾带空白的单号。单号 01 与 1 分开。五列一致只留一行，承运商不参与本报表。再发现同号就报错，即使其中一行已取消或落在区间外。返回的查询只汇总已检查的数据。文件读取期间仍需上游保证不可变。

执行页首 unittest 命令，核对 [test_overlapping_exports_and_corrections](test_weekly_freight.py) 的单数与分：

```text
overlap: 3/750 -> 2/450; four conflicts blocked; retry 2/450
```

2026-12-26，macOS 26.5 arm64、Python 3.13.7、Polars 2.2.0。两轮各四项通过。重复 300 分仅算一次，另计 150 分。改金额、换仓、取消、跨周修订均拒绝，空号与带空格单号被拦截。还原正确文件并换序重算结果相同。保留上次已发布结果并标明时段，修正后整批替换，勿追加。未验证自动裁决版本、并发发布或大批次内存上限。

官方示例：[去重](https://docs.pola.rs/api/python/stable/reference/dataframe/api/polars.DataFrame.unique.html) · [重复值判断](https://docs.pola.rs/api/python/stable/reference/series/api/polars.Series.is_duplicated.html)
