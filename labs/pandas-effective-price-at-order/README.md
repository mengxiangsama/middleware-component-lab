# pandas merge_asof：订单对账只能取当时已生效的价格

**解决什么问题：** 报价每隔几秒变化。订单在 10:00:04 提交，上一报价是 1190 分，10:00:05 有新价 1490 分。按“时间最近”连接会把尚未生效的新价补给历史订单。

**怎么使用：** 先统一时区和主键类型，按订单时间、报价生效时间分别全表升序，不能把仓库列放在时间前面排序。用 `by=["warehouse", "sku"]` 隔离报价范围，`direction="backward"` 只取当时或之前，`tolerance=pd.Timedelta("30s")` 限制报价有效年龄。同仓同 SKU 同一生效时间有多个修订时，先按约定版本去重；找不到有效报价保留未知并送对账，别补 0 或借用别仓。

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r labs/pandas-effective-price-at-order/requirements.txt
.venv/bin/python -B labs/pandas-effective-price-at-order/verify.py
```

实际 pandas 2.2.3 和 Python 3.12.16 注入合成数据，验证最近匹配误取 1490 分，向后匹配按修订取 1190 分，西仓同刻独立取 990 分，年龄 30 秒通过、31 秒未知；从未有报价也未知。用分为整数并保留空值。没有接报价 API、流水或支付系统；真实回放还可能需要“何时收到修订”的记账时间，不能只按生效时间事后倒灌。示例只对账，不替代订单成交时保存的价格快照。

[pandas merge_asof](https://pandas.pydata.org/pandas-docs/version/2.2.3/reference/api/pandas.merge_asof.html) · [上游测试](https://github.com/pandas-dev/pandas/blob/v2.2.3/pandas/tests/reshape/merge/test_merge_asof.py)
