# SQLite data_version：让库存读缓存发现另一个连接的提交

**解决什么问题？** 仓库看板进程读本机 SQLite，把库存数量缓存起来；导入进程更新文件后，看板仍显示旧数。每次都全量查询太频繁，但随便比较两个连接的版本，或先查旧数据再给它盖上新版本，也会漏刷新。

**怎么用？** 让缓存持有一个短查询、自动提交的固定读连接。每轮先在该连接读 `PRAGMA main.data_version`，差异才重读。缓存保留读取数据**之前**拿到的标记。连接重建时丢弃旧标记；同一连接提交不会改变它自己的标记，应用自己写入时需显式使缓存失效。

## 最小接入

1. 长寿命读进程用一条连接查询；不要在每轮从连接池随机拿一条连接比较整数，也不要用跨事务的旧读快照。
2. 用 `PRAGMA main.data_version` 取得数据库级信号。它只是本连接的「另一连接提交过」提示，不是逐 SKU 的更新序号。没有变化而业务需要强一致时，直接查询或使用业务版本。
3. 标记变了就重读一份可用快照，用**刷新前**的标记保存。事务隔离读和缓存刷新是不同场景，不把这个轮询当实时推送或跨设备协调。

## 运行验证

需要带 `sqlite3` 的 Python 3.9+，使用本地临时 WAL 文件与真实连接：

```sh
python3 -B labs/sqlite-inventory-cache-data-version/verify.py
```

| 写入与读取顺序 | 数量及结果 |
| --- | --- |
| 同一连接提交 | 库内 4→5，版本信号不变，显式刷新才取新值 |
| 另一连接写入 6 但回滚 | 看板仍 5，信号与内容都不变 |
| 另一连接提交 8 | 信号变化，重新读到 8 |
| 先读出 8，另一连接提交 9，再错误地取信号 | 旧的 8 被贴上新信号，后续误以为已刷新；正确方案取到 9 |
| 关闭旧读连接后重开 | 无条件建立新的缓存读状态，读到 9 |

测试用明确的连接执行顺序重现时序，不假设版本数值或增长幅度。只验单机 SQLite/WAL 与合成库存，未验证线程池、分布式、实时通知或压力性能。参考 [SQLite PRAGMA data_version](https://www.sqlite.org/pragma.html#pragma_data_version) · [SQLite 事务隔离](https://www.sqlite.org/isolation.html) · [官方测试](https://github.com/sqlite/sqlite/blob/master/test/dataversion1.test)。

<a id="sqlite-reader"></a>
## 盘点导出很慢，补货提交后看板仍停在旧数量

[返回库存展示选型](../../docs/scenarios/stock-display-out-of-order.md#sqlite-reader)。看板不能等整张盘点表读完才刷新。把导出移到单独连接，保留它读到的一致快照。看板的短查询用完立即关闭游标。`in_transaction` 为假只能说明底层处于自动提交模式，不能排除未完成的查询仍在读旧快照。

### 在看板的刷新回调接入

本例使用本机 WAL 文件，表为 `stock(sku TEXT PRIMARY KEY, units INTEGER NOT NULL)`，固定货号 `000042`。写入进程负责建表和提交。将 [watcher.py](watcher.py) 和 [verify.py](verify.py) 放在同一导入目录，修改后者的 SKU 以适配实际货号。在同一线程初始化一次，按现有刷新周期调用，退出时关闭。

```python
from contextlib import closing
from watcher import StockWatcher

with closing(StockWatcher("store.db")) as watcher:
    units = watcher.poll()  # 实际看板在此作用域内重复调用
    print("未找到记录" if units is None else units)
```

- 只读连接只做短查询，不交给导出任务。重复轮询不写库。先取标记、再查数量，中间发生提交时下轮可再查。重连新建观察器，第一次无条件读库。
- 查不到行就清掉旧数量。零是有效数量，不能用真值判断。查询失败会抛出异常，调用方应标记数据暂不可用，短暂占用可有限退避重试，持续失败需核查文件权限、WAL 访问和表结构。示例未实现自动重试。
- 专用连接不能缩短导出快照的寿命。长导出仍需及时关闭游标并监控 WAL。未测试多线程、文件替换、断电和压力，也不能凭看板扣库存。

### 实测与复现

2026-12-24，macOS 26.5 arm64，Python 3.13.7 自带 SQLite 3.50.4。[复现脚本](verify_cursor.py) 在临时 WAL 文件中保持导出游标未读完，用另一连接把 4 改成 8，再对照两条读路径。没有依赖延时或外部服务。

```sh
python3 -B labs/sqlite-inventory-cache-data-version/verify_cursor.py
```

```text
export open: in_transaction=False, committed=8, shared=4, dedicated=8
export closed: shared=8, uncommitted and rolled back: dedicated=8
deleted=missing, restored=0, reopened=9 PASS
```

关闭导出游标后，共用连接也读到 8。把库存改成 99 但不提交，再回滚，独立看板两次都读到 8。删除后连续两次返回缺行，补回 0 后能读到 0。关掉看板、写入 9、重连后读到 9。

参考 [版本信号](https://www.sqlite.org/pragma.html#pragma_data_version)、[隐式事务](https://www.sqlite.org/lang_transaction.html)、[Python 连接](https://docs.python.org/3.13/library/sqlite3.html)、[官方测试](https://raw.githubusercontent.com/sqlite/sqlite/master/test/dataversion1.test)。

<a id="sqlite-stock-switch"></a>
## 门店切换了库存快照，看板怎么仍有四件？

[库存展示选型](../../docs/scenarios/stock-display-out-of-order.md#sqlite-stock-switch)。同库补货可用前面的版本信号。若门店定期收到完整库存文件，发布程序把 current 软链接从 A 指向 B，A 本身没有新提交。一直轮询 A 就会错过 B 的零库存。

1. 使用受信任的本地目录和支持符号链接的文件系统。发布者先生成独立、完整、已关闭的 SQLite 文件，每版用不同路径，核对后在同目录创建临时链接，再用 os.replace 切换链接。单发布者负责切换，保留仍可能被读的旧版。不要替换打开的数据库文件，也不要只复制活动 WAL 库的主文件。
2. 看板按逻辑路径创建 [StockWatcher](watcher.py)，例如 `StockWatcher("current")`，不要预先解析链接。单线程每轮 poll 开头解析目标，目标不变沿用原连接。目标改变就只读打开新库，首次查询成功才换连接与缓存。读完用 close 释放。解析后才发生的切换留到下一轮发现。
3. 本例中数量 0 表示确实售罄，None 表示缺行。数量检查失败、路径异常或 SQLite 查询失败应显示不可用并告警，不能回显旧数或补零。修正链接后再 poll。回切已知旧版也会生效，防止错误降版须由发布方另行核验版本。看板不能替代下单扣库存。

在仓库根目录用带 sqlite3 的 Python 3.9+ 跑[切库断言](verify_replace.py)，无外部服务。另跑上面两个命令回归固定文件和导出游标。

```sh
python3 -B labs/sqlite-inventory-cache-data-version/verify_replace.py
```

2026-12-24，macOS 26.5 arm64、Python 3.13.7、SQLite 3.50.4。旧实现输出 `a=4 switched_to_b=4`，零库存断言失败。修复后两次独立执行均输出：

```text
a=4 switched_to_b=0
missing=unavailable bad_schema=unavailable
restored=9 rollback=4 SQLite 3.50.4 PASS
```

B 重读仍为 0。断链不创建空库，缺表抛错。原看板切到 C 读到 9，再切回 A 读到 4。仅验证临时本地文件、单发布者与单线程顺序切换。未覆盖同路径覆盖、远程文件系统、并发发布、断电恢复、数据内容验真或版本审批。

[只读 URI](https://www.sqlite.org/uri.html) · [连接内版本](https://www.sqlite.org/pragma.html#pragma_data_version) · [文件名与打开连接](https://www.sqlite.org/howtocorrupt.html) · [官方用例](https://raw.githubusercontent.com/sqlite/sqlite/master/test/dataversion1.test) · [链接解析](https://docs.python.org/3.13/library/pathlib.html)

<a id="stock-row"></a>
## 换库后如何避免把异常余额显示为库存？

[库存看板](../../docs/scenarios/stock-display-out-of-order.md#stock-row)只接受一个 SKU 对应一条整数余额。普通 SQLite 表的 INTEGER 声明允许保存无法转换的文字。旧版取第一行，既可能返回 unknown，也可能掩盖第二条冲突余额。

在 [watcher.py](watcher.py) 的 poll 外层捕获 ValueError 并显示不可用。不要把错误补零。刷新时 [read_units](verify.py) 对同一个 SKU 最多取两行。无行返回 None，只有一行且取回整数才接受，零有效。拒绝异常时不发布候选缓存。修正源数据并发布新文件后再轮询，持续失败需告警。若实际按仓位存多行，先确定仓位维度与汇总规则。

使用 Python 3.9+ 自带 sqlite3，在仓库根目录运行：

~~~sh
python3 -B labs/sqlite-inventory-cache-data-version/verify_replace.py
python3 -B labs/sqlite-inventory-cache-data-version/verify_cursor.py
python3 -B labs/sqlite-inventory-cache-data-version/verify.py
~~~

2026-12-28，macOS 26.5 arm64、Python 3.13.7、SQLite 3.50.4。[切库测试](verify_replace.py)使用临时数据库和本地符号链接。旧版在文字库存处未抛错。修复后三次均输出：

~~~text
text fraction null duplicate rejected twice; recovered=0
restored=9 rollback=4 SQLite 3.50.4 PASS
~~~

依次发布 unknown、1.5、NULL 和同一 SKU 两行（4 与 0），每种连续两次轮询均拒绝。切回有效库后依次读到 0、9、4。另两项回归覆盖删行后缺失、恢复为零、导出占用旧快照和提交信号。检查针对 SQLite 转换后的值，不验证原始文本格式、负数策略、库存真伪、多发布者竞争或 UI 告警。

[SQLite 类型规则](https://www.sqlite.org/datatype3.html) · [官方类型测试](https://raw.githubusercontent.com/sqlite/sqlite/master/test/types.test) · [Python 查询接口](https://docs.python.org/3.13/library/sqlite3.html)
