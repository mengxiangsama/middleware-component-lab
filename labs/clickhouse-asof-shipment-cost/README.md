# ClickHouse ASOF JOIN 匹配发货时已生效的供货成本

供应商调整成本后，按当前报价复算历史发货会改写当时的账面成本。ClickHouse 的 `ASOF LEFT JOIN` 可以按供应商、货品和发货时间关联成本历史，找到发货当时最近一次已生效的单价。缺少历史成本的发货记录仍在查询结果里，便于对账时补录。

| 组件 | 在项目里的用法 |
| --- | --- |
| 发货记录 | 提供发货单号、供应商、货品、发货时间和数量。 |
| 供应商成本历史 | 按供应商、货品和生效时间为每个版本保存一个 `Decimal` 单价。 |
| ClickHouse `ASOF LEFT JOIN` | 先匹配供应商和货品，再选取满足 `成本生效时间 <= 发货时间` 的最近版本。 |
| 对账报表 | 用匹配单价乘以发货数量，并展示缺少历史成本的单据。 |

## 接入步骤

1. 维护发货明细和成本版本。示例的两个时间列使用相同的 UTC 类型，每个供应商、货品和生效时刻对应一条成本。[建表和样例数据](setup.sql)
2. 在 `ASOF LEFT JOIN` 的 `ON` 条件里，对供应商和货品做等值匹配，再用 `shipment.shipped_at >= cost.effective_at` 向过去查找。刚好等于生效时刻的发货使用该版本。[完整查询](query.sql)
3. 给右表定义 `price_found=1`。当 `join_use_nulls=0` 且没有匹配时，这个标记会采用类型默认值 0。查询据此将生效时间、单价和货品成本显示为 SQL `NULL`，同时保留已匹配版本中的真实 `0.00`。
4. 对账时保留命中的成本版本和合计。同一供应商与货品在同一生效时刻有多个版本的业务，可在关联前先按明确的版本规则选定一条记录。

## 运行与验证

示例实测使用 Python 3.13。验证使用 chDB 4.5.1 与官方 chDB Core 26.11.1，在进程内运行 ClickHouse SQL。以下命令从仓库根目录执行，安装在临时虚拟环境中。

```sh
(
  set -eu
  venv_dir=$(mktemp -d)
  trap 'find "$venv_dir" -depth -delete' EXIT
  python3 -m venv "$venv_dir"
  "$venv_dir/bin/python" -m pip install --no-cache-dir -r labs/clickhouse-asof-shipment-cost/requirements.txt
  "$venv_dir/bin/python" labs/clickhouse-asof-shipment-cost/verify.py
)
```

实测 ClickHouse 引擎版本为 26.11.1.1。以下日期时间为 UTC。每条记录的供应商、货品、命中生效时间、单价和计算金额都由脚本验证。

| 发货单 | 命中的生效时间 | 单价 | 发货成本 |
| --- | --- | ---: | ---: |
| shipment-101 | NULL | NULL | NULL |
| shipment-102 | 04-02 02:00:00 | 11.20 | 22.40 |
| shipment-103 | 04-02 02:00:00 | 11.20 | 44.80 |
| shipment-104 | 04-02 05:00:00 | 13.45 | 40.35 |
| shipment-105 | 04-02 01:00:00 | 77.00 | 77.00 |
| shipment-106 | 04-02 01:00:00 | 0.00 | 0.00 |

`shipment-101` 发货前有其他供应商和货品的报价，本单对应的历史成本为空。`shipment-102` 刚好命中生效时刻。`shipment-104` 使用当时的 13.45，未来生效的 99.00 未进入本单计算。

## 官方资料

- [ClickHouse ASOF JOIN](https://clickhouse.com/docs/reference/statements/select/join#asof-join-usage)
- [ClickHouse Decimal 类型](https://clickhouse.com/docs/sql-reference/data-types/decimal)
- [chDB 4.5.1 发行说明](https://github.com/chdb-io/chdb/releases/tag/v4.5.1)
