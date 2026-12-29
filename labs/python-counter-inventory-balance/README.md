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
# accepted 首次写入，replay 原样重传，conflict 留存异议，closed 拒收迟到件
rows = review(path, "day1", expected_rows)  # 有争议抛 DisputedScan
```

按批次和流水查出所有版本，核对仓、SKU 和件数。流水主键包含五列，同内容重试不新增行。封账前出现多个版本时整批拒绝出表，原记录重传也不会消除异议。事件件数须为正整数，保留编码前导零。不同流水即使内容相同也要分别计数。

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

<a id="seal"></a>
## 防止迟到扫码改写已出的盘点表

只有查看需求时可以随时运行 review。实测先扫一件匹配账面，review 返回空列表，补录另一件后再查会变为盘盈一件。需固定报表时，使用 [ledger.py](ledger.py) 的 seal，先按上文 initialize 建表和触发器。适用于单机、清单可放入内存的批次，核对时会占用写锁。设备端完成清单与账面清单分别提供，禁止用缺省空列表代替未到数据。

```python
from ledger import seal

# 独立汇总各设备已结束批次的全部事件，包含每笔的原始内容
manifest = [("A-1", "east", "001", 1), ("B-1", "west", "001", 1)]
report = seal(path, "d", [("east", "001", 2)], manifest)
# 两笔都经 accept 接收后返回 [["east", "001", -1], ["west", "001", 1]]
```

- BEGIN IMMEDIATE 让写入和封账依次执行。缺行、多行、同数换号、内容不同或声明重号抛 ManifestMismatch。检查来源，补传漏项后按原流水重试。已收同号多版本抛 DisputedScan，留待复核。锁忙沿用限次退避。
- 表 sealed 按批次保存按仓与 SKU 汇总的账面、排序后的事件明细和结果。重试允许清单换序，已封批次不接受不同输入。可用 `SELECT report FROM sealed WHERE batch = ?` 核对持久结果。确实没有任何扫码且所有设备已确认时才传空清单，此时全部账面数计为短缺。
- 封账后 accept 仅对原样重传返回 replay，其余合法上报先写[迟到件档案](#late)，返回 closed，不写入正式扫码表。调用方保留原始报文并人工复核。[SQLite 插入触发器](https://www.sqlite.org/lang_createtrigger.html)还会拒绝直接 INSERT。只允许应用按追加协议访问，未防任意 SQL 修改、删除或移除触发器。

从仓库根运行[封账验证](verify_seal.py)，依赖同上，无需预建文件。

```sh
python3 -B labs/python-counter-inventory-balance/verify_seal.py
```

2026-12-28，macOS 26.5 arm64、CPython 3.13.7、SQLite 3.50.4。两次独立运行均输出

```text
manifest checked; sealed east -1 west +1; reopen replay; late insert blocked
disputed batch blocked; explicit empty manifest east -2
20 seal/upload races: no accepted row omitted
```

用两个线程和独立文件库连接同时提交封账与一笔清单外扫码，逐次检查两种允许结果。写入成功则旧清单封账失败，核对新清单后重新封账。封账成功则补传被拒。另按固定顺序覆盖两条路径。未验证设备侧清单生成、断电恢复或多节点封账。

<a id="devices"></a>
## 设备没上传，是零件还是没完成？

[盘点接收服务](../../docs/scenarios/warehouse-stocktake-reconciliation.md#devices)在开盘前拿到 A、B 两台设备的可信名单。账面 3 件，A 扫两笔各一件，B 没有扫码。目标是等 B 明确完成、A 的两笔原始记录和独立清单全部到齐，再认定少一件。

1. 本机文件库使用 [ledger.py](ledger.py)。启动时执行 initialize(path) 建表，开盘前调用 `register(path, batch, ["A", "B"])`，成功后才开放接收。顺序不同的同一名单可重发，不能中途缩减。批次号不复用。
2. 设备号不含冒号，每批从 1 起逐笔连续编号，重传保留原号。接收端按设备身份校验后调用 `accept(path, batch, "A:1", "east", "001", 1)`。设备停扫后独立发送最后序号，调用 `finish(path, batch, "A", 2)` 和 `finish(path, batch, "B", 0)`。序号按流水笔数计，与每笔包含几件无关。相同标记重发安全，未知设备或改号被拒，冲突须隔离复核，原标记不会自动失效。
3. 服务端固定调用 `seal(path, batch, book, manifest, require_devices=True)`。默认模式允许未登记名册的旧流程，适合已有上游完成证明的场合。SQLite 写事务内检查全部标记、独立明细的设备与序号、去重后的接收记录，再由 Counter 算差异。未完成不写结果。锁忙或回包丢失重试原请求。若名册或最终序号本身错误，暂停本批并另开批次复核。
4. 这是封账校验，接收接口不会主动拦截所有错误设备流水。错误流水会阻止明细匹配。未实现终端认证、设备自动发现、故障设备替换或库存调整。

仓库根运行[验证程序](verify_devices.py)，只需 Python 3.13 及内置 SQLite。

~~~sh
python3 -B labs/python-counter-inventory-balance/verify_devices.py
python3 -B labs/python-counter-inventory-balance/verify_seal.py
~~~

2026-12-29，macOS 26.5 arm64、Python 3.13.7、SQLite 3.50.4。两次独立文件库实测均输出

~~~text
no_roster=blocked offline=blocked zero=confirmed gap=blocked missing_upload=blocked replay=east:-1
12 completion/seal races converged; explicit empty=east:-3 3.50.4
~~~

每轮另用 12 个空批次让完成标记与封账竞争。先封账只能拒绝或读到已提交的标记，完成后重试均为东仓少 3 件。原有 20 次封账与补传竞争回归通过。

[SQLite 写事务](https://www.sqlite.org/lang_transaction.html) · [重复插入处理](https://www.sqlite.org/lang_upsert.html) · [SQLite 官方测试](https://raw.githubusercontent.com/sqlite/sqlite/version-3.50.4/test/upsert1.test) · [Python 事务示例](https://raw.githubusercontent.com/python/cpython/v3.13.7/Doc/library/sqlite3.rst)

<a id="late"></a>
## 盘点表已出，迟到件怎样留给复核人员？

[盘点封账](../../docs/scenarios/warehouse-stocktake-reconciliation.md#late)后仅拒收会让复核人员无法追溯迟到内容。沿用 [ledger.py](ledger.py) 的文件库，服务启动时执行 initialize(path) 创建 late_scans。升级前已被拒绝的记录不会自动补回，需按留存原件重送。

1. 接收接口调用 `accept(path, batch, event, warehouse, sku, units)`。在同一 SQLite 写事务中判断是否封账并归档。封账前仍走原入账逻辑。封账后完全匹配原流水则返回 replay，不生成待核记录。
2. 归档的 changed 表示原批已有同号但内容不同，new 表示原批没有该流水号。分类只与正式记录比较。批次、流水号、仓、SKU 和件数完全相同只留一次，同号不同件数分别保留。只保存结构化内容，不统计上报次数。
3. 收到 closed 后提示原批未入账。锁忙或归档写入失败抛异常，不确认成功。先修复再原样重发。复核入口调用 `late_scans(path, batch)`，按流水号比对各版本和原始凭据，不按到达顺序挑选。直接写 scans 会被触发器拒绝，无法代替接收接口。

从仓库根运行[独立文件库验证](verify_late.py)，只需 Python 3.13 和内置 SQLite。

~~~sh
python3 -B labs/python-counter-inventory-balance/verify_late.py
python3 -B labs/python-counter-inventory-balance/verify_seal.py
~~~

2026-12-29，macOS 26.5 arm64、Python 3.13.7、SQLite 3.50.4。两轮均用触发器阻断归档，确认无记录后移除，重试并丢弃响应，再次提交仍只有一条。随后 8 个连接并发补传同一新流水，再补另一件数。重开后待核共 3 条，正式流水仍为 1 条。

~~~text
archive failure raised; retry and replay kept one changed observation
8 concurrent retries=1 new row; variants=3 scans=1 sealed=east:-1
~~~

另验其他批次不可见。该轮只验归档。后续见[本地复核决定](#review-decision)，留存期限和自动调账仍未验。参见上节 SQLite 写事务与重复插入资料。

<a id="review-decision"></a>
## 同号补传 2 件和 3 件，两人同时复核怎么办？

若只需原始凭据，沿用 [late_scans](ledger.py)。若要分派未处理项，在同一 SQLite 文件中另存复核决定，按批次、流水、仓、SKU 和件数锁定一条补传内容。不要按流水号整组销项。此方案适合单机、每条内容只接受一次最终决定的流程。

在复核后台启动时先执行 ledger.initialize，再执行 [initialize_reviews](review.py)。列表从 pending 读取。操作员核实原始凭据后，服务端从已认证会话取得人员标识，为本次操作保存全局唯一请求号。以下示例假定已存在对应补传：

```python
from review import initialize_reviews, pending, decide

initialize_reviews(path)
print(pending(path, "day"))
result = decide(path, "day", "A:1", "east", "001", 2,
                request_id="req-ann", reviewer="ann", action="recount", evidence="photo-8")
```

- SQLite 用 BEGIN IMMEDIATE 串行检查与写入，复合主键限制一条决定，外键指向归档。recorded 表示提交。recount 表示建议另开复盘批，dismiss 表示无需复盘。两者都不修改封账或库存。
- 回包丢失时原样重传，replay 表示已提交。request_conflict 表示同号内容改变，停止重试。already_decided 时重读决定，not_found 时核对批次和原始归档。锁忙可退避后有限次重试，其他写入错误先排查原因再按原号恢复。
- 需要撤销、双人会签或多节点协调时，应另建审批历史和授权流程。示例没有校验人员身份、凭据真实性，也不自动创建复盘工单。

仓库根运行[复核回归](verify_review.py)，依赖 Python 3.13 标准库。

```sh
python3 -B labs/python-counter-inventory-balance/verify_late.py
python3 -B labs/python-counter-inventory-balance/verify_review.py
```

2026-12-30，macOS 26.5 arm64、Python 3.13.7、SQLite 3.50.4 临时文件库。两连接对 2 件记录提交相反决定，只有一次成功，3 件仍待核。后者锁忙和插入失败后恢复，丢弃回包再重试不新增，重开后东仓仍少一件。

```text
two reviewers: recorded=1 already_decided=1 replay=1 pending_units=3
busy + failed insert recovered: reviews=2 pending=0 archived=2 sealed=east:-1
```

[SQLite 事务](https://sqlite.org/lang_transaction.html) · [外键](https://sqlite.org/foreignkeys.html)
