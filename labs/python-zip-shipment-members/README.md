# Python zipfile：发货包里有两个同名报表时拒绝导入

**解决什么问题？** 供应商重打包时把两版文件都追加到同一个 ZIP，两份都叫 `shipment.csv`，一份 2 件、一份 7 件。只按文件名取内容，可能读到一份，也看不出归档里另有不同内容。

**怎么用？** 用 `ZipFile.infolist()` 取得所有目录成员，再按既定文件清单检查每个成员恰好出现一次。通过后按已核准的 `ZipInfo` 对象读内容，不先把归档解包进工作目录。对账元数据也要和实际行数对齐。

## 最小接入

1. 导入契约明确约定成员文件名、编码、大小、CSV 表头与批次信息。例程只接受 `shipment.csv`、`batch.json` 各一个。
2. 由网关或收件任务先限制整体输入大小。读出目录后拒绝同名、缺失和额外成员；这一步不是原文件签名或来源验证。
3. 读入已选成员，按字符串保留运单号，检查行数与件数。只有全部通过才把这个批次提交给下游。示例不提供通用解压器。

## 运行和验证

只需 Python 3.9+ 标准库：

```sh
python3 -B labs/python-zip-shipment-members/verify.py
```

实测单报表有 000021 和 000038，共 7 件；重新打包保留两份时，按名读取返回后一个 7 件版本，用成员对象分别读出 2 件和 7 件，严格导入拒绝。缺清单或多出评审附件也拒绝，没有发布部分结果。只验证本机合成小文件、目录枚举与报表，不涉及生产文件、签名或网络。

参考 [Python zipfile](https://docs.python.org/3.12/library/zipfile.html) · [CPython 3.12 实现](https://github.com/python/cpython/blob/3.12/Lib/zipfile/__init__.py)。

<a id="manifest-rows"></a>
## 清单写了两次行数，后一项正好对得上，能收吗？

拒收整包。即便 ZIP 只有一个 `batch.json`，默认解码也可能只留下末项。单行报表用 `true` 或 `1.0` 同样能通过旧版字典相等判断。本例约定行数必须是 JSON 整数字面量。

在 [import_batch](verify.py) 读取成员后，用 `object_pairs_hook` 按解码后的字段名查重，再检查 `type(rows) is int`，最后与 CSV 去重校验通过的运单数比对。这里固定批次 B-01，接入时从可信收件记录取得预期批次。遇错隔离原件，请上游更正并整包重传。只有函数成功返回后才交付下游，多个消费者仍需在入库事务里按供货方和批次防重。

2026-12-29，macOS 26.5 arm64、CPython 3.13.7 标准库。仓库根目录执行以下[回归](verify_contract.py)：

```sh
python3 -B labs/python-zip-shipment-members/verify.py
python3 -B labs/python-zip-shipment-members/verify_contract.py
python3 -B -O labs/python-zip-shipment-members/verify_contract.py
```

修复前单行 000021 的清单分别写 `"rows":2,"rows":1`、`"rows":true`、`"rows":1.0` 均误收 2 件。修复后首条命令仍输出 PASS（两票 7 件），后两条各 3 项 OK。重复键（含转义同名）、非整数及数目不符均被拒，改回单个整数 1 得到 `corrected batch: (['000021'], 2)`。仅测本地临时 ZIP，未联调网关、并发入库或签名。

[JSON 重名字段](https://docs.python.org/3.13/library/json.html#repeated-names-within-an-object) · [布尔类型](https://docs.python.org/3.13/library/stdtypes.html#boolean-type-bool) · [CPython 解码用例](https://github.com/python/cpython/blob/v3.13.7/Lib/test/test_json/test_decode.py)

<a id="zip-receipt"></a>
## 发货包换批号重复导入，怎样保住原记录？

**解决什么业务问题？** A 批的 000021 为 2 件、000038 为 5 件。两个任务同时收 A，只应入库一次。B 批先写新票 000099，第二票却是 000021，必须连第一票也撤回。

**建议怎么使用？** 对单来源、单机、运单号永久唯一的小包，在文件接收服务完成授权和暂存后，用 [read_lines](verify.py) 读取已校验的同一份明细。预期批号由可信任务提供。仅核对报表可沿用 import_batch。要保存接收结果则接入 [receive](receive.py)，使用 Python 标准库，在实验目录导入：

~~~python
import sqlite3
from contextlib import closing
from receive import SCHEMA, receive

with closing(sqlite3.connect(db_path, isolation_level=None, timeout=3)) as db:
    db.execute("PRAGMA foreign_keys=ON")
    # 仅首次建空库时执行 db.executescript(SCHEMA)
    result = receive(db, zip_path, expected_batch)
~~~

- 明细不可空，运单是保留前导零的 ASCII 数字串。共享读取函数要求件数为 ASCII 数字、介于 1 与 2^63−1，拒绝空白、下划线等宽松整数写法。
- 每个任务独立连接，在 [BEGIN IMMEDIATE](https://sqlite.org/lang_transaction.html) 后检查回执。新批次一次提交回执和所有明细，返回 accepted。断线后按原批号和内容重试，逐票相同返回 replay，不比较 ZIP 字节或行序。
- 冲突整批回滚，查明原因再处理。已收批次禁止覆盖，未收批次移除重票并更正清单后可重传。锁忙时有限退避重试整个调用。保留回执和原始明细，删除会破坏防重。核对时用 `SELECT batch, tracking, units FROM shipment ORDER BY batch, tracking` 和 `SELECT batch FROM receipt`。

仓库根运行[入库测试](verify_receive.py)和原有回归，无第三方依赖。

~~~sh
python3 -B labs/python-zip-shipment-members/verify_receive.py
python3 -B labs/python-zip-shipment-members/verify.py
python3 -B labs/python-zip-shipment-members/verify_contract.py
~~~

2026-12-31，macOS 26.5 arm64、CPython 3.13.7、SQLite 3.50.4。两轮临时 ZIP 和文件库实测，入库及清单测试另用 -O 通过：

~~~text
race=accepted+replay reordered=replay swapped=conflict retained=2/7
overlap=rollback corrected=3/8
~~~

同批互换件数仍是 7 件，被拒后原两票未变。B 失败后没有回执，更正后共三票 8 件。未测真实网关、来源验真、多库或承运商复用编号。

<a id="carrier-receipt"></a>
## 发货 ZIP 传错承运商，怎样避免串用另一家的回执？

**解决什么业务问题？** EAST 和 WEST 同时使用批次 A、运单 000021，分别报 2 件和 5 件。两份都要保留，各自重试只返回原结果，任何一家的失败都不能改动另一家的记录。

**建议怎么使用？** 在接收服务先从可信任务取得稳定的承运商代码和批次，再调用 [receive_carrier](receive.py)。沿用[单来源连接](#zip-receipt)的空闲连接设置，每个连接开启外键。在独立空库一次性执行 db.executescript(CARRIER_SCHEMA)。原单来源库不能直接套用新表，须先核对旧数据归属或继续分库。

~~~python
from receive import CARRIER_SCHEMA, receive_carrier

result = receive_carrier(db, zip_path, "A", "EAST")
~~~

- [清单读取](verify.py)要求 batch.json 如 `{"carrier":"EAST","batch":"A","rows":1}`。承运商代码为大写字母开头的 1 至 32 位大写字母、数字或下划线。文件声明必须匹配接收任务，不能拿文件声明当身份凭据。
- 回执唯一键为承运商和批号，运单唯一键为承运商和运单号。[复合外键](https://sqlite.org/foreignkeys.html#fk_composite)禁止明细引用另一家回执。锁忙或回执丢失时用原任务和原明细有限重试。同一家同批改件数或跨批重票时整批回滚，核对差异后再处理。传错来源时先核对任务和文件，禁止自动改投。
- 按 `SELECT carrier,batch,tracking,units FROM shipment ORDER BY carrier,batch,tracking` 核对。保留承运商维度做汇总和后续关联。若同一家公司内部还会复用编号，应先明确唯一的交运身份。

从仓库根用 Python 标准库运行[并发测试](verify_carrier.py)，另跑上节三条命令检查原单来源流程。

~~~sh
python3 -B labs/python-zip-shipment-members/verify_carrier.py
~~~

2026-12-31，macOS 26.5 arm64、CPython 3.13.7、SQLite 3.50.4。两轮四连接并发和额外 -O 模式均通过：

~~~text
A/000021: EAST=2 WEST=5 accepted=2 replay=2 wrong carrier rejected
EAST/B rolled back, WEST/B accepted, foreign receipt rejected
~~~

EAST 的 B 批第二票重复，第一票及回执一起回滚。WEST 的 B 批随后成功，直接借用该回执插入 EAST 明细被外键拒绝。仅验同机独立文件库与合成 ZIP，未验生产鉴权、历史数据迁移或多机写入。
