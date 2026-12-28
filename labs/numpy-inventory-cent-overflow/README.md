# NumPy 批量盘点金额：在乘法和汇总前检查整数类型

## 这个组件在项目中解决什么问题

盘点导出要算「库存数量 × 单价分」。为了省内存使用了 32 位整数时，单行乘法可能已经溢出。即便最后把 `sum()` 改为 64 位，也只能累加已经错了的行。NumPy 可以在每一步显式选择 dtype，并在不能保证 64 位范围时退回精确整数计算。

预期是合成两行得到 3,600,000,100 分，不被静默算成负数；若总额确实写不进数据库的有符号 BIGINT，则报错而不是回绕。

## 怎么使用

1. 准备 Python 3.11+，在虚拟环境安装 `python -m pip install -r labs/numpy-inventory-cent-overflow/requirements.txt`。输入是对齐的数量及非负整数分；实际报表若有退款或单位不一致，先制定单独口径。
2. [实现](value.py) 在整数转换之前检查输入范围。安全线走 `np.multiply(..., dtype=np.int64)`，再用 `sum(dtype=np.int64)`。上界检查用 Python 整数，不在固定宽度数组中执行可能已经溢出的试算。
3. 若保守上界超过最大值，改用 Python 整数核对实际结果；只有真实总额超出有符号 BIGINT 才拒绝。给数据库写入前保留整数分，不经过浮点。

```sh
python3 -B -m unittest discover -s labs/numpy-inventory-cent-overflow -v
```

## 怎么核对结果

Debian 13 x86_64 云电脑、CPython 3.12.16、NumPy 2.3.5。实际跑 NumPy 数组、乘法和汇总。

| 输入 | 实测 |
| --- | --- |
| 30,000×120,000，再加 2×50 | int32 乘完才以 int64 求和得到 −694,967,196；计算前提升类型得到 3,600,000,100 |
| 合计刚好达到最大有符号 BIGINT，或再多 1 | 前者精确返回，后者拒绝 |
| 浮点、负单价或行数不匹配 | 拒绝明确不在本例口径的输入 |

只验证这类整数库存金额，不声称执行性能、生产金额上限或数据库连接。

- [NumPy 数值类型与溢出](https://numpy.org/doc/2.3/user/basics.types.html#overflow-errors) · [sum 官方文档](https://numpy.org/doc/2.3/reference/generated/numpy.sum.html) · [官方 ufunc 测试](https://github.com/numpy/numpy/blob/v2.3.5/numpy/_core/tests/test_ufunc.py)

<a id="valuation"></a>
## 盘点封账后如何按分仓成本计算盈亏？

对[盘点分仓差额](../../docs/scenarios/warehouse-stocktake-reconciliation.md#valuation)，先用 [SQLite 流水](../python-counter-inventory-balance/ledger.py)完成[封账](../python-counter-inventory-balance/README.md#seal)。只对已经按相同顺序对齐的非负数组直接用 inventory_value_cents。正负差异混合或单价顺序不同，按以下步骤接入。

1. 在计价服务中调用 [value_batch(path, batch, prices)](valuation.py)。path 指向同一已初始化的本机 SQLite 文件。prices 每行依次为批次号、仓号、SKU、非负整数单价分。使用单一币种及计量单位。保留字符串前导零，只传非零差异的成本行，重复、缺项、多项和错批都拒绝。
2. 同一写事务中读取 sealed.report、按键配价并把明细和两项金额写入 stocktake_value。返回盘盈分与盘亏分，后者是正数，净额用前者减后者。无差异时传空清单。适合能在短事务内处理的单机小批次，大批量需另测写锁等待。
3. 锁忙时限次退避，回复丢失后以同批同价重试。换序结果不变，价格冲突时核对已存 lines，不能覆盖原结果。计价没有与封账一起提交，未找到金额记录时应展示待计价。

在独立虚拟环境从仓库根运行[联调脚本](verify_snapshot.py)、[封账回归](../python-counter-inventory-balance/verify_seal.py)和[金额边界回归](test_value.py)。Python 3.13.7 已验，流水连接要求 Python 3.12 及以上。

```sh
python3 -m pip install -r labs/numpy-inventory-cent-overflow/requirements.txt
python3 -B labs/numpy-inventory-cent-overflow/verify_snapshot.py
python3 -B labs/python-counter-inventory-balance/verify_seal.py
python3 -B -m unittest discover -s labs/numpy-inventory-cent-overflow -v
```

```text
units net=0 positional=+700; gain=500 loss=1200 net=-700; changed cost blocked
overflow left no row; concurrent costs one winner; reopened D, R, Z
NumPy 2.3.5 SQLite 3.50.4
```

2026-12-28，macOS 26.5 arm64、Python 3.13.7。两轮各用新临时文件，重连后以 `SELECT batch,gain,loss FROM stocktake_value ORDER BY batch` 核对。D 为 500 和 1200。R 的两个连接以不同单价争写 30000 件盘亏，仅保留 3600000000 或 3900000000 分中的一种。Z 为零差异。L 超限无记录。另验原三项金额测试及 20 次封账与补传竞争。未验证实际仓库或财务入账。

[NumPy 乘法](https://numpy.org/doc/2.3/reference/generated/numpy.multiply.html) · [上游计算测试](https://raw.githubusercontent.com/numpy/numpy/v2.3.5/numpy/_core/tests/test_ufunc.py) · [SQLite 事务](https://www.sqlite.org/lang_transaction.html) · [上游锁测试](https://raw.githubusercontent.com/sqlite/sqlite/version-3.50.4/test/lock.test)
