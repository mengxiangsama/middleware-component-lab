# Python Counter：盘点总数相同，也要保留每个仓和 SKU 的短缺

## 这个组件在项目中解决什么问题

仓库期望 12 件，实扫也有 12 件；东补西缺时，全局总数相同不代表无差异。直接写 `scanned - expected` 会返回正值，盘亏的负数不会保留。复核人需要同时看到盘盈和盘亏，且不把同一 SKU 在两个仓的差额抵消。

## 怎么使用

若扫码会重传，先按下方[流水接收步骤](#scan-ledger)处理。两种路径见[盘点场景](../../docs/scenarios/warehouse-stocktake-reconciliation.md)。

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

2026-12-07 Debian 13 x86_64 / CPython 3.12.16 实测：两边都是 12 件，但仓和 SKU 有四组差异（-3/+3/-2/+2）。只出现于任一侧的 SKU 都列出，盘盈盘亏各 5；没有差异的键不列，反序扫描结果相同。仅合成计数，不涉及盘点生产库、重放去重、自动补库存或事件事务。

参考：[Python Counter API](https://docs.python.org/3.12/library/collections.html#collections.Counter) · [CPython 标准库](https://github.com/python/cpython/blob/3.12/Lib/collections/__init__.py)

<a id="scan-ledger"></a>
## 断网后重复上传同一笔扫码

用 [ledger.py](ledger.py) 接收事件，[verify_ledger.py](verify_ledger.py) 在独立临时文件中运行。使用 CPython 3.12+ 自带 sqlite3，SQLite 需支持 UPSERT（3.24+）。每次调用独占一个连接，显式使用旧式事务控制和 BEGIN IMMEDIATE，连接上下文提交或回滚，再关闭。请使用可写本地目录。

```sh
python3 -B labs/python-counter-inventory-balance/verify.py
python3 -B labs/python-counter-inventory-balance/verify_ledger.py
```

在该实验目录导入以下接口。path 由接收服务指定，expected_rows 为冻结的 (仓库字符串, SKU 字符串, 非负整数件数) 列表。

```python
from ledger import initialize, accept, review

initialize(path)
status = accept(path, "day1", "scanner7-1", "east", "001", 1)
# accepted 首次写入，replay 原样重传，conflict 留存异议并转人工
rows = review(path, "day1", expected_rows)  # 有争议抛 DisputedScan
```

按批次和流水查出所有版本，核对仓、SKU 和件数。流水主键包含五列，同内容重试不新增行。出现多个版本时整批拒绝出表，原记录重传也不会消除异议。事件件数须为正整数，保留编码前导零。不同流水即使内容相同也要分别计数。

```sql
SELECT warehouse, sku, units FROM scans
WHERE batch = ? AND event = ? ORDER BY warehouse, sku, units;
```

2026-12-28，macOS 26.5 arm64、CPython 3.13.7、SQLite 3.50.4。原 [Counter 示例](verify.py) 回归仍为四组差异、盈亏各 5 件。两次独立运行流水测试均得到

```text
SQLite 3.50.4
raw replay hides shortage; concurrent accepted=1 replay=1; reopened east 001 -1
busy left no row; retry: east -1 west +1
day1 e1: 4 variants, review blocked; day2: two distinct scans balanced
```

两线程各开连接重交一笔，重开后仍少一件。另一连接占写锁时立即收到 SQLITE_BUSY，释放后补交西仓一件，净额为零仍列出两仓。分别改仓、改编码、改件数，连同原始行共四个版本，复核被阻止。新批次两笔真实扫描可以平账。测试结束自动移除临时文件。留存期限应覆盖所有可能的重传，示例不执行过期删除、跨库同步或库存回写。

参考：[事务与锁](https://www.sqlite.org/lang_transaction.html) · [UPSERT](https://www.sqlite.org/lang_upsert.html) · [SQLite 3.50.4 官方用例](https://raw.githubusercontent.com/sqlite/sqlite/version-3.50.4/test/upsert1.test) · [Python sqlite3](https://docs.python.org/3.13/library/sqlite3.html) · [Counter](https://docs.python.org/3.13/library/collections.html)
