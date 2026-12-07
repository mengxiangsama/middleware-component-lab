# Python Counter：盘点总数相同，也要保留每个仓和 SKU 的短缺

## 这个组件在项目中解决什么问题

仓库期望 12 件，实扫也有 12 件；东补西缺时，全局总数相同不代表无差异。直接写 `scanned - expected` 会返回正值，盘亏的负数不会保留。复核人需要同时看到盘盈和盘亏，且不把同一 SKU 在两个仓的差额抵消。

## 怎么使用

1. 先确保扫描输入已经按事件去重，按 `(仓库, SKU)` 分别统计期望和实扫。编码按字符串，不去掉前导零。
2. 使用 `copy()` 和 `subtract()` 得到有符号差，过滤恰好为零的键。正值代表盘盈，负值代表盘亏；分别汇总两类，不直接用净额表示是否通过。

```python
delta = scanned.copy()
delta.subtract(expected)
review_rows = [(key, n) for key, n in sorted(delta.items()) if n != 0]
```

从仓库根目录运行，需 Python 3.10+，无第三方库：

```sh
python3 -B labs/python-counter-inventory-balance/verify.py
```

Debian 13 x86_64 / CPython 3.12.16 实测：两边都是 12 件，但仓和 SKU 有四组差异（-3/+3/-2/+2）。只出现于任一侧的 SKU 都列出，盘盈盘亏各 5；没有差异的键不列，反序扫描结果相同。仅合成计数，不涉及盘点生产库、重放去重、自动补库存或事件事务。

参考：[Python Counter API](https://docs.python.org/3.12/library/collections.html#collections.Counter) · [CPython 标准库](https://github.com/python/cpython/blob/3.12/Lib/collections/__init__.py)
