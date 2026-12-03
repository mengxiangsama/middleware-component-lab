# Polars + Python 按北京时间汇总各仓发货运费

发货服务按批次导出 CSV，时间戳统一用 UTC。仓库周报按北京时间的周一划周，因此 UTC 周日 16:00 对应北京时间的下周一 00:00。Python 明确报表区间，Polars 用同一个延迟查询扫描多份导出，按北京时间和仓库统计已发货单数及运费。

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
