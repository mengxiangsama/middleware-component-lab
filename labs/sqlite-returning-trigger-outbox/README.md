# SQLite RETURNING：用 AFTER 触发器算出的件数写入发货事件

**解决什么问题？** 旧系统在写包裹行后由数据库触发器把包装数换算为件数。写入接口拿到的 `INSERT ... RETURNING` 有行号，却可能是触发器修改前的件数。若直接拿这个值写待发事件，发货明细和下游事件就不一致。

**怎么用？** 把 `RETURNING` 用来取这类不被触发器改动的主键，读完并关闭语句，再用同一事务按主键查询最终业务字段。用查询结果写入 outbox，确认事务提交后才允许投递端读取。没有旧触发器约束的新系统，可考虑直接在写入语句里计算或使用适合的生成列，不必为此新引入触发器。

若登记后未收到回包，先看[换包装规格后重传原票](#producer-replay)。

## 接入与数据流

运单和 SKU 均用字符串；SKU `000042` 每包有 4 件，仓库登记 3 包。旧表 `pieces` 初值为 0，`AFTER INSERT` 将其更新为 12。

1. 开启事务。参数化插入发货行，消费并关闭 `RETURNING id, pieces` 的结果。只用稳定的 `id` 定位后续业务字段。
2. 同连接查 `SELECT pieces FROM shipment_line WHERE id=?`，这里读取的是触发器实际写入的 12。把 `line_id, pieces` 写到 outbox 并提交。异常则回滚。
3. 发送端用另一个连接读取已提交的 outbox。验收对账同时核对明细和事件的件数，而不是只检查两边各有一条记录。

```sql
BEGIN;
INSERT INTO shipment_line(shipment_no, sku, packs)
VALUES (?, ?, ?) RETURNING id;
SELECT pieces FROM shipment_line WHERE id = ?;
INSERT INTO outbox(line_id, pieces) VALUES (?, ?);
COMMIT;
```

## 运行示例

需 Python 3 和 SQLite ≥ 3.35，Python 自带的 `sqlite3` 即可。完整表结构、触发器、独立读连接和两条运单都在 [verify.py](verify.py)。

```sh
python3 -B labs/sqlite-returning-trigger-outbox/verify.py
```

| 写法 | RETURNING 件数 | 明细最终件数 | outbox 件数 |
| --- | ---: | ---: | ---: |
| 直接写回调值，运单 000031 | 0 | 12 | 0（错误） |
| 按返回行号重读，运单 000032 | 0 | 12 | 12 |

两次提交之前，独立读连接均读取不到相应 outbox 行；提交之后才比较了落盘结果。用真实 SQLite 验证，不涉及生产数据库、外部消息发送或投递去重。这里只保证准确记录待发内容，不提供“恰好一次”投递。

参见 [SQLite RETURNING：限制](https://sqlite.org/lang_returning.html#limitations_and_caveats) 与 [SQLite 官方测试](https://github.com/sqlite/sqlite/blob/master/test/returning1.test)。

<a id="producer-replay"></a>

## 登记发货没收到回包，重传时每包件数变了

**解决什么业务问题？** 仓库登记运单 `000033`，SKU `000042` 共 3 包，每包 4 件。写进程退出，终端没收到回包。包装资料此时改成每包 6 件。原票到底该返回 12 件还是 18 件？

**建议怎么使用？** 先确认以什么时刻的包装资料为准。若按**第一次成功提交**结算，在发货登记接口调用 [`register()`](register.py)。已提交的原请求返回原行号和 12 件。未提交的请求重试时首次落库，按新规格记 18 件。若现场贴标时就已锁定 12 件，须把当时的包装版本或换算快照随请求保存并参与判重。本例不能从一次未提交的写入恢复贴标值。

### 接入与核对

适用于单库、一票一个 SKU、运单号永不复用、业务行不可改写、重试期内保留事件或[归档回执](#archive)的场景。多仓重号或一票多行要重新定义业务键。直接重复 INSERT 只得到唯一键错误。按运单号忽略冲突又会把同票改包数当成成功。

1. 沿用 [表、触发器与连接配置](verify.py)。每个写入者用独立连接、开启外键、显式控制事务。传入文本运单号、文本 SKU 和正整数包数。调用方不包外层事务。
2. `BEGIN IMMEDIATE` 取得写权限后按运单号查明细，左联待发事件和归档回执。首次登记仅取 `RETURNING id`，结束语句后通过 `INSERT ... SELECT` 把触发器最终件数写入事件。核对两边均为相同正整数，提交成功才返回。事件写失败或乘积溢出为浮点数时回滚。
3. 已有明细时先比原 SKU 和包数。同号异参抛出 `RequestConflict`，保留现场并核对原单。输入相同但事件和回执同时缺失、同时存在或数量不符抛出 `ReceiptMismatch`，先查原始单据和投递记录，不能直接补发。两边一起被改成相同的错误值需要独立凭据才能识别。
4. 写锁竞争可能在开始时返回 `SQLITE_BUSY`。回滚日志模式下读者也可能阻塞提交，此时示例显式回滚仍活动的事务。调用方对锁忙做有上限的退避，整笔重试。回包不明时换连接用原号原参数查验，避免换号重复登记。

以下最小调用可在 `labs/sqlite-returning-trigger-outbox/` 下用 Python 运行。内存库仅演示接入，下面的中断测试使用独立文件库。

```python
from contextlib import closing
from verify import SCHEMA, connect
from register import register

with closing(connect(":memory:")) as db:
    db.executescript(SCHEMA)  # 只用于初始化空测试库
    print(register(db, "000033", "000042", 3))  # (1, 12)
    db.execute("UPDATE sku_pack SET pieces_per_pack = 6 WHERE sku = '000042'")
    print(register(db, "000033", "000042", 3))  # (1, 12)
    print(register(db, "000034", "000042", 3))  # (2, 18)
```

用 Python 3.11+（测试读取 SQLite 异常码）和 SQLite 3.35+，无需外部包。以下命令在仓库根执行。测试自动建文件库，使用独立连接核对两张表的完整记录，退出时清理。

```sh
python3 -B labs/sqlite-returning-trigger-outbox/verify_replay.py
python3 -O -B labs/sqlite-returning-trigger-outbox/verify_replay.py
```

### 2026-12-19 本机证据

macOS 26.5 arm64，CPython 3.13.7，SQLite 3.50.4。[8 个用例](verify_replay.py)在普通和优化模式下均为 `OK`。两次中断分别在独立文件库中让写进程调用 `os._exit`，父进程检查退出码、重开数据库，再把包装规格从 4 改为 6。

| 路径 | 实际核对结果 |
| --- | --- |
| 写完两表、提交前退出 71 | 两表均空。重传首次成功，明细和事件各 18 件 |
| 提交成功、答复前退出 72 | 直接重插报 `SQLITE_CONSTRAINT_UNIQUE`。原请求重试返回 `(1,12)`，两表不变。新票 `000034` 返回 `(2,18)` |
| 同票改为 2 包，或换成每包 4 件的另一 SKU | 两个请求都能算出 12 件，仍分别拒绝，原记录不变 |
| 另一连接持写锁 | 两次均命中锁忙。对方回滚后可首写，对方提交后只回读，最终各一行 |
| 读者阻塞提交（DELETE 日志模式） | 追踪到 `COMMIT` 后紧接 `ROLLBACK`，两表为空。读者退出事务后重试一次落成 12 件 |
| 事件写入触发 ABORT | 明细也回滚，解除故障后原请求成功 |
| 事件改为 11、0 或被删除 | 三次均暂停核查，重试未修改数据 |
| 非法包数及大整数乘积溢出 | 两表均无记录 |

原始 [RETURNING 对照](verify.py)在两种模式下也复跑通过，明细与事件分别为 12/0 和 12/12。另在内存副本中只把每包 4 件改为 5 件，保留期望值 12。旧版用 `assert` 核对，`python3 -O` 下实际 15 件仍打印 PASS。现用显式检查，同条件下报 `AssertionError` 并退出 1。

上述历史实验仅验证本地写入和进程退出。未覆盖整机断电、自动调度退避、合法清理事件后的长期去重或外部投递。已发未标记、消息重投等问题见[发货事件场景](../../docs/scenarios/shipment-outbox-event.md)。

官方依据见 [SQLite 3.50.4](https://www.sqlite.org/releaselog/3_50_4.html)、[事务与锁忙](https://www.sqlite.org/lang_transaction.html)、[双连接锁测试](https://github.com/sqlite/sqlite/blob/version-3.50.4/test/lock3.test)、[算术溢出](https://www.sqlite.org/lang_expr.html)和 [Python 子进程退出](https://docs.python.org/3.13/library/os.html#os._exit)。

<a id="archive"></a>
## 已投递的事件移出待发表后，同票重传还能返回原件数吗？

若待发表不大，保留原事件更简单。需要缩小待发表时，可以保留不可变的发货明细和一份本地投递回执。这里每票只有一个事件，行号与运单号永久不复用。适用于单库自管待发表，不能直接套用在仍需读取这些行的 CDC 链路。

1. 旧库上线前单独执行 [SCHEMA](verify.py) 中新增的 CREATE TABLE delivery_receipt，保留已有表，不重跑整段建表。已有待发记录仍可核对。旧事件已删且无独立凭据时暂停核查，不凭明细推造投递成功。
2. 投递方在事务外核实最终确认及其与原事件的绑定，才调用 [archive_confirmed](register.py)，依次传入独立连接、运单号、原行号、原件数、全局唯一确认号。结果不明先查投递记录。写回执和删待发行同事务提交，首次返回 True，同凭据重试返回 False。错件数、换确认号、跨票复用确认号均停止处理。
3. 登记只接受待发行或归档回执之一且件数一致。锁忙时有限退避，原号重试整笔。删除失败会连回执一起回滚，先排除故障再用同一凭据重试归档。仍需下游按稳定事件 ID 去重，尤其是投递已成功但本地尚未记账时。

2026-12-29，macOS 26.5 arm64、Python 3.13.7、SQLite 3.50.4。在仓库根运行[文件库测试](verify_replay.py)：

```sh
python3 -B labs/sqlite-returning-trigger-outbox/verify.py
python3 -B labs/sqlite-returning-trigger-outbox/verify_replay.py
python3 -B -O labs/sqlite-returning-trigger-outbox/verify_replay.py
```

普通与优化模式各 11 项通过。原票 3 包，每包 4 件。归档后重开库改为每包 6 件，同票仍取 12 件，独立连接查到一个回执、零条待发。删除故障和双连接交错分别得到：

```text
archive rollback: queued=1 receipts=0; retry OK; reused confirmation blocked
archive: replay=(1,12), queued=0, receipts=1, dual evidence blocked
archive overlap: SQLITE_BUSY -> replay=(1,12) queued=0
```

确认号来自测试输入。未验真实消息投递、凭据验真、旧库迁移、回执到期清除或断电恢复。
