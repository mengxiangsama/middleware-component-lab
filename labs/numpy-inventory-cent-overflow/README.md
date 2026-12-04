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
