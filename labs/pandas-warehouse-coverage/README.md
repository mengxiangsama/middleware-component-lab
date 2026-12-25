# pandas：对账表把实收 0、金额未知与没有上报分开

**解决什么问题：**仓库对账默认分组求和时，实收 0、发了记录但没填金额，以及当天根本没上报，都可能显示 0。另有一条带金额却无仓库编号，默认分组还会丢掉它。

**怎么使用：**金额保留可空整数分，先核对非空仓库编号是否在字典内，再转分类。分组显式设 `observed=True, dropna=False`；同时汇总行数、已知金额数、`sum(min_count=1)`。最后才用预期仓库清单补展示行，把仓库缺失单列核对，不填假零。

1. 在 Python 3.12 或 3.13 的虚拟环境安装 `python -m pip install -r labs/pandas-warehouse-coverage/requirements.txt`。
2. 从仓库根运行 `python3 -B labs/pandas-warehouse-coverage/verify.py`。首批东仓两条都是 0，西仓一条没有金额，南仓未上报。缺仓条目 1190 分保留并阻止正式金额输出。
3. 按[整仓实收展示规则](#fee-coverage)区分已知小计与正式金额。

历史验证环境为 Debian 13 / CPython 3.12.16 / pandas 2.2.3。仅使用内存 DataFrame 与合成样本。未接真实仓库、数据库和看板；不测试任意大计数溢出，实际分析也应按批次核对完整性。

[pandas 2.2.3 groupby](https://pandas.pydata.org/pandas-docs/version/2.2/reference/api/pandas.DataFrame.groupby.html) · [分组 sum](https://pandas.pydata.org/pandas-docs/version/2.2/reference/api/pandas.core.groupby.SeriesGroupBy.sum.html) · [上游分类用例](https://github.com/pandas-dev/pandas/blob/v2.2.3/pandas/tests/groupby/test_categorical.py)

<a id="fee-coverage"></a>
## 部分金额没填，为什么已知小计仍然是零？

[分仓实收看板](../../docs/scenarios/shipment-reconciliation-freshness.md#fee-coverage)不应把小计当成整仓实收。仅用 sum(min_count=1) 可以排除全空组，却会把 0 和空值合计成 0。在票号去重、封账及业务日核对后，用 [summarize](coverage_report.py) 替代直接求和。传入同一批的 warehouse、可空 Int64 类型的 fee_cents 及独立的预期仓号列表。返回分仓表和未归仓汇总。

| 状态 | 判断与展示 |
| --- | --- |
| complete | 有行且每行都有金额。无未归仓记录时正式金额可为 0 |
| partial | 有部分金额，known_cents 仅供排查，fee_cents 为空 |
| unknown | 有行但金额全空 |
| absent | 名单中有仓，明细中无行 |

空仓号以缺失值传入。存在未归仓行时，即使其他仓状态 complete，正式金额列也全部置空。名单重复、为空或出现名单外仓号则拒绝重算。单仓合计用 Python 整数先检查范围，超过 Int64 就报错，代价是多遍历明细。处理小批次时可接受。

补齐原票金额或仓号后按完整快照重算，不能把更正行直接追加。换序不影响结果。重复源行、整票丢失及并发覆盖需要上游按票和批次控制。失败时由发布方标记本批不可用，保留上版及其原时间。

在上方虚拟环境从仓库根执行 `python3 -B labs/pandas-warehouse-coverage/verify.py`。2026-12-26，macOS 26.5 arm64、Python 3.13.7、pandas 2.2.3，[两组样本](verify.py)独立运行两次均通过。

```text
pandas 2.2.3: unsafe summary {'east': 0, 'west': 0, 'south': 0}
missing warehouse bucket=1190; publication blocked
east=0 west=partial(known=0) south=unknown north=absent
west corrected=125; reordered replay unchanged; empty batch absent
Int64 overflow and underflow rejected
```

首批验证未归仓 1190 分的处理。第二批没有未归仓行，西仓第二票补填 125 分后重算。另验空批次、名单异常与正负越界。未验证数据库发布、真实仓历和看板渲染。
