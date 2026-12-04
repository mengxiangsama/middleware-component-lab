# pandas merge：校验发货明细与订单头的关联

## 解决什么问题，怎么使用

两个承运商都给出订单号 `000123`，每个订单可能有多条带 SKU 和数量的明细。核对发货时，需要按「承运商 + 订单号」找到唯一订单头，明细号、SKU 和数量仍绑定在同一行。重复订单头不能把 4 件放大成 7 件，找不到订单头的行也不能悄悄消失。

需要 Python 3.11+、pandas 2.2.3。已有依赖可直接运行；需要安装时建议在独立虚拟环境运行 `python -m pip install pandas==2.2.3`。

```sh
python3 -B labs/pandas-shipment-join-guard/verify.py
```

## 接入步骤

1. 分别给 CSV 两侧的承运商、订单号、明细号等身份列声明字符串类型，禁止类型推断丢前导零。样例显式使用 `keep_default_na=False`，这样像 `NA` 一类实际编码不会被默认解释为空值；另行拒绝空串、纯空白及显式空值。
2. 明细对订单头是多对一，用 `merge(on=["carrier", "order_ref"], how="left", validate="many_to_one", indicator=True)`。右侧同键重复就拒绝整份输入，不随机挑一行。
3. 检查 `_merge`，有 `left_only` 就报出未匹配的来源行；全部匹配才计算数量或写入。需要拒绝重复明细时，单独按真实明细标识做校验；关联校验不会替你做业务去重。
4. pandas 默认可以把两边空键匹配到一起，不能把它当成有效关联。示例也没有把不同承运商给出的同名字段解释成同一个业务 ID。

## 如何核对

正常 CSV 得到 3 行 4 件，A/B 承运商虽然订单号相同，但各有自己的运单号。复制 A 的订单头，没加校验会得到 5 行 7 件，打开校验拒绝；遗漏 B 的头或两边键为空也拒绝。真实 pandas 在内存中解析测试 CSV，不连接供应商或业务数据库。

[pandas 2.2.3 merge 文档](https://pandas.pydata.org/pandas-docs/version/2.2.3/reference/api/pandas.DataFrame.merge.html) · [pandas 官方 merge 测试](https://github.com/pandas-dev/pandas/blob/v2.2.3/pandas/tests/reshape/merge/test_merge.py)
