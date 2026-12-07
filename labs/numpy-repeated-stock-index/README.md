# NumPy：同一个库位索引被重复命中时，每条库存变动都要累加

**解决什么问题：** 扫码批次里东仓 SKU `000042` 先加 2、加 5、撤回 1，正确净变动是 6。NumPy 的 `total[idx] += delta` 在高级索引包含重复位置时可能在临时结果里计算后覆盖，实测却成为 -1。

**怎么使用：** 按事件 ID 先去掉完全相同的重投（同 ID 不同载荷拒绝）；随后将 `(仓, 文本 SKU)` 映射到连续索引。真正不同的事件即使命中同一索引也要累加，用 `np.add.at(total, idx, delta)`，不要按 SKU 去重事件。选择能容纳业务上界的整型，并独立校验合计。

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r labs/numpy-repeated-stock-index/requirements.txt
.venv/bin/python -B labs/numpy-repeated-stock-index/verify.py
```

| 仓 / SKU | 普通高级索引 `+=` | `np.add.at` |
| --- | ---: | ---: |
| E / `000042` | -1 | 6 |
| E / `42` | 3 | 3 |
| W / `000042` | -4 | 0 |

Linux / CPython 3.12.16 / NumPy 2.3.5 真实运行这组合成事件；7 条接收、6 条唯一、净变动合计 9。此处只验证重复索引和整数增减，不代表支持溢出、并发原子性或跨批幂等；实际库存写入仍需持久化事件身份和交易边界。

[NumPy ufunc.at](https://numpy.org/doc/stable/reference/generated/numpy.ufunc.at.html) · [高级索引赋值](https://numpy.org/doc/stable/user/basics.indexing.html#assigning-values-to-indexed-arrays) · [上游测试](https://github.com/numpy/numpy/blob/main/numpy/_core/tests/test_ufunc.py)
