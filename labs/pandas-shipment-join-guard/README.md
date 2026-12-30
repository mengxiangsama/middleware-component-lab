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
3. 检查 `_merge`，有 `left_only` 就报出未匹配的来源行；全部匹配才计算数量或写入。合并前先按[明细标识](#line-guard)拒绝重复行，关联校验只约束右侧唯一性。
4. pandas 默认可以把两边空键匹配到一起，不能把它当成有效关联。示例也没有把不同承运商给出的同名字段解释成同一个业务 ID。

## 如何核对

正常 CSV 得到 3 行 4 件，A/B 承运商虽然订单号相同，但各有自己的运单号。复制 A 的订单头，没加校验会得到 5 行 7 件，打开校验拒绝；遗漏 B 的头或两边键为空也拒绝。真实 pandas 在内存中解析测试 CSV，不连接供应商或业务数据库。

[pandas 2.2.3 merge 文档](https://pandas.pydata.org/pandas-docs/version/2.2.3/reference/api/pandas.DataFrame.merge.html) · [pandas 官方 merge 测试](https://github.com/pandas-dev/pandas/blob/v2.2.3/pandas/tests/reshape/merge/test_merge.py)

<a id="line-guard"></a>
## 同一批发货导出有重叠，怎样防止重复计件？

假设同一承运商的同一订单内，行号唯一且不可拆分。将本批各文件按固定顺序拼接，再调用 [checked_merge](verify.py)。先拒绝空行号，用 [duplicated](https://pandas.pydata.org/pandas-docs/version/2.2.3/reference/api/pandas.DataFrame.duplicated.html) 对承运商、订单号、行号三列设置 `keep=False`，一次报告所有重复位置（拼接后的数据记录从 1 开始，不含表头，与 DataFrame 索引无关）。标识按原文比较，纯空白无效。若允许分包，要先约定包裹级标识。

[复现重叠](verify_lines.py)把 A 的第一条 2 件明细又带入一次，订单头仍唯一，多对一关联也会算出 6 件。同号同内容、改 SKU 或改数量都阻断整批，核实源文件后完整重导，不能随意保留第一行。相同行号跨承运商或跨订单可以共存。

2026-12-29，macOS 26.5 arm64，Python 3.13.7、pandas 2.2.3、NumPy 2.2.6，独立环境运行：

```sh
python3 -m pip install pandas==2.2.3 numpy==2.2.6
python3 -B labs/pandas-shipment-join-guard/verify.py
python3 -B labs/pandas-shipment-join-guard/verify_lines.py
```

```text
pandas 2.2.3: accepted 3 lines/4 units; unchecked duplicate yields 5 lines/7 units; duplicate, unmatched, null and blank keys rejected
unchecked lines: 6 units; replay/SKU/quantity conflicts rejected at [1, 4]
blank refs rejected; other order accepted; corrected batch twice: 3 lines/4 units each
```

两次重算各得 4 件。这里只验证内存预检，未验证跨批并发写入。落库仍需唯一约束及事务内核对既有内容。无写入时失败无需冲销。返回[发货文件导入](../../docs/scenarios/shipment-file-import.md#line-guard)。

<a id="units-range"></a>
## 发货合计变成负数

订单头匹配只能证明关联关系。纯出库文件在汇总前调用上述 read 和 checked_merge，取返回表的 units 求和。约定每行用无前导零的 ASCII 正整数，单行与整批都不超过 9223372036854775807。若允许拆零或退货，先另定单位及方向。

[读取实现](verify.py)采用 [pandas 2.2.3 解析器](https://raw.githubusercontent.com/pandas-dev/pandas/v2.2.3/pandas/io/parsers/readers.py)的 Python 引擎和 [字符串类型](https://pandas.pydata.org/pandas-docs/version/2.2/reference/api/pandas.read_csv.html)，保留科学计数、空字符等原文供拒收。用 Python 整数累计到首个越界记录就拒绝，避免[定长整数求和回绕](https://numpy.org/doc/stable/reference/generated/numpy.sum.html)。只对本批正数求和有效，跨批合计须重新检查。

2026-12-30，macOS 26.5 arm64，Python 3.13.7，pandas 2.2.3，NumPy 2.6.0。原三行首件数改成上限，旧逻辑合计 -9223372036854775807，改成 -1 得 1，改成 1e2 得 102.0。修复后运行上面的两个脚本仍得原结果，再跑[数量回归](verify_units.py)。

```sh
python3 -B labs/pandas-shipment-join-guard/verify_units.py
```

```text
invalid lines rejected: 11; batch overflow rejected at record 2
accepted total: 9223372036854775807; corrected twice: 4 units each
```

序号从第一条数据算起。上限加 1 在第二行拒绝，首行改为上限减 2 后三行恰好达标。失败未写库，修正后两次各得 4 件。未测并发入库或退货冲销。返回[场景](../../docs/scenarios/shipment-file-import.md#units-range)。

<a id="persist-lines"></a>
## 多批发货文件重叠，回执丢失后怎样重传？

在单机导入服务中，部署时调用 [initialize](import_lines.py) 创建专用文件库。每次把同一库路径及两份 CSV 文本交给 ingest，返回本次新增行数。只处理固定表头、结构已验、订单与明细标识稳定的纯出库增量文件。编号按原文比较，缺行不表示撤回。

1. pandas 先做[批内检查](#units-range)。SQLite 需要 3.37+ 支持 STRICT，开启外键，用 [BEGIN IMMEDIATE](https://www.sqlite.org/lang_transaction.html) 在查重前取得写权限。不同承运商可以使用相同订单号。
2. 先核对订单的运单绑定，再按三列主键查明细。相同内容跳过，新行插入。任一冲突由 [连接上下文](https://docs.python.org/3.13/library/sqlite3.html#how-to-use-the-connection-context-manager) 回滚整批，连同刚创建的订单。隔离冲突文件，核对原单后重交，不覆盖历史。
3. 锁忙时释放占用后有界退避，提交结果不明则重传原批并查库。新增零行也可能是回执丢失后的成功重放。只核对累计状态，不能恢复首次返回值。若要触发库存扣减，还需独立的可靠投递与幂等消费。

2026-12-30，macOS 26.5 arm64、Python 3.13.7、pandas 2.2.3、NumPy 2.6.0、SQLite 3.50.4。沿用本页依赖，运行[临时文件库测试](verify_import.py)。

```sh
python3 -B labs/pandas-shipment-join-guard/verify_import.py
```

```text
parallel inserts: 0 + 3; replay: 0; persisted: 3 lines / 4 units
SKU, units, shipment conflicts rolled back; busy retry: 4 lines / 7 units
```

两线程各用独立连接。第二批先插 C 再遇 A 冲突，重连左连接两表，与原三行逐列一致。持写锁时零等待失败，解锁后重交，忽略返回值再提交一次，只多 C 的 3 件。模拟丢回执，未测网络故障、断电、跨机写入、拆单和更正冲销。返回[发货导入](../../docs/scenarios/shipment-file-import.md#persist-lines)。
