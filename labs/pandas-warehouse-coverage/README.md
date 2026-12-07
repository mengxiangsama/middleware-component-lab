# pandas：对账表把实收 0、金额未知与没有上报分开

**解决什么问题：**仓库对账默认分组求和时，实收 0、发了记录但没填金额，以及当天根本没上报，都可能显示 0。另有一条带金额却无仓库编号，默认分组还会丢掉它。

**怎么使用：**金额保留可空整数分，先核对非空仓库编号是否在字典内，再转分类。分组显式设 `observed=True, dropna=False`；同时汇总行数、已知金额数、`sum(min_count=1)`。最后才用预期仓库清单补展示行，把仓库缺失单列核对，不填假零。

1. 在 Python 3.12 的虚拟环境安装 `python -m pip install -r labs/pandas-warehouse-coverage/requirements.txt`。
2. 从仓库根运行 `python3 -B labs/pandas-warehouse-coverage/verify.py`。东仓两条都是 0；西仓一条没有金额；南仓未上报；缺仓条目 1190 分保留。
3. 把这三个指标交给看板：有已知金额才展示合计；有行无金额标为“金额未知”；实际无行标为“未上报”。如果一个仓同时有已知和未知金额，应再标出“汇总不完整”，别把部分金额当整仓实收。

Debian 13 / CPython 3.12.16 / pandas 2.2.3。仅使用内存 DataFrame 与合成样本。未接真实仓库、数据库和看板；不测试任意大计数溢出，实际分析也应按批次核对完整性。

[pandas 2.2.3 groupby](https://pandas.pydata.org/pandas-docs/version/2.2/reference/api/pandas.DataFrame.groupby.html) · [分组 sum](https://pandas.pydata.org/pandas-docs/version/2.2/reference/api/pandas.core.groupby.SeriesGroupBy.sum.html) · [上游分类用例](https://github.com/pandas-dev/pandas/blob/v2.2.3/pandas/tests/groupby/test_categorical.py)
