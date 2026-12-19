# DuckDB：增量发货事件中区分没带运单号与明确清空

## 这个组件在项目中解决什么问题

发货增量只发送变更字段。订单 A 是打包备注变了，没有带运单号，旧号应保留；订单 B 明确发送 `"tracking": null`，旧号必须撤下。订单 C 撤号后又只改备注，不得复活旧号。对所有事件直接取最新值，或习惯性跳过所有 NULL，分别会犯这两个错误。

## 怎么使用

若同一报文写了两次运单号，或同一修订发生重传，先看[批次接收与历史核查](#duplicate-tracking)。

1. 和来源确认规则：**缺键不改、JSON null 清空、字符串替换**。业务主键加单调修订号唯一，运单号始终按字符串；若来源承诺每条是完整状态，用[全量状态教程](../duckdb-shipment-cleared-label/README.md)。
2. 保留事件原始字段存在性，不要在入库时把缺键和 JSON null 都转换成同一个 SQL NULL。先用 `json_exists` 筛曾更新这个字段的事件，再用 `arg_max_null` 保留最新更新的值和相应修订号。全订单修订和运单字段修订分别保存。
3. 展示端区分从未接到事件、接到事件但从未报告运单、已明确清空和当前有号；明确清空时不从历史回填。

查询核心见 [project.sql](project.sql)：

```sql
max(revision) AS order_rev,
max(revision) FILTER (WHERE json_exists(payload, '$.tracking')) AS tracking_rev,
arg_max_null(json_extract_string(payload, '$.tracking'), revision)
  FILTER (WHERE json_exists(payload, '$.tracking')) AS tracking
```

从仓库根目录运行，需 Python 3.12 或 3.13、pip 和 DuckDB 1.4.4 的 wheel，脚本仅在临时目录安装，不接生产库：

```sh
sh labs/duckdb-shipment-patch-presence/verify.sh
```

| 订单 | 末次状态（订单修订 / 运单修订 / 值） |
| --- | --- |
| A 只改备注 | 2 / 1 / 000021 |
| B 撤号 | 2 / 2 / NULL |
| C 撤号再加备注 | 3 / 2 / NULL |
| D 尚无事件 | NULL / NULL / NULL |
| E 有事件，从未上报运单 | 2 / NULL / NULL |
| F 替换旧运单 | 2 / 2 / 000072 |

2026-12-07 实测 Debian 13 x86_64、CPython 3.12.16、真实 DuckDB 1.4.4：倒序载入相同，冲突修订和数字类型运单均拒绝。不是通用 JSON 合并或同步协议，不假定任何承运商、平台的实际数据约定；当时未覆盖重传去重。若历史被截断，应先装载可靠基线。

参考：[DuckDB JSON 提取与存在检查](https://duckdb.org/docs/stable/data/json/json_functions) · [DuckDB 聚合函数](https://duckdb.org/docs/stable/sql/functions/aggregates) · [DuckDB 1.4.4 JSON 实现](https://github.com/duckdb/duckdb/tree/v1.4.4/extension/json)

<a id="duplicate-tracking"></a>

## 同一条增量里写了两次运单号，撤号还能生效吗？

**解决什么业务问题？** 发货列表只应显示当前有效的号码。接到 `{"tracking":"000021","tracking":null}` 时，两种值互相矛盾。旧表只检查 JSON 路径的类型，在 DuckDB 1.4.4 中读到第一项 `000021`，交换两项后却读到 NULL。即使订单与修订号唯一，这条记录也能通过旧约束。

**建议怎么使用？** 先核对上游交付的是[全量状态](../duckdb-shipment-cleared-label/README.md)还是增量。对增量，接收原文时拒绝重复字段，冲突批次停止交付。旧表读到含重复顶层键的历史时，标为 `DUPLICATE_KEYS` 并遮住单号。用权威原件复核，不根据字段位置猜哪一项有效。

### 接入顺序

1. [建表](schema.sql)并装载授权范围内的订单。示例假定订单号全局唯一，每单一个当前运单，来源给出单调正整数修订号和完整历史。多门店复用单号或一单多票时，主键、外键、重放检查、分组和关联都应包含相应的门店和包裹标识。来源断档要先补历史或提供基线。
2. 在批次接收处将严格解码的 UTF-8 **原文**传给 [apply_batch](ingest.py)。先用 `object_pairs_hook` 检查每层对象的成员名，转义后的同名键也会被拒。不要先转为字典或重新序列化。约定只有小写 `tracking` 修改号码，缺键保持，JSON null 清空，非空且无首尾空白的字符串替换。其他字段不更新号码。表约束另查顶层键唯一和运单类型，不能代替接收端的全部校验。
3. 只在提交成功之后确认批次。从[查询](project.sql)读五列，依次为订单、最新订单修订、最近一次运单字段修订、当前号和状态。仅 `CURRENT` 有当前值。即使有当前值，也须另行核对发货权限和承运状态。原有两个错误聚合移到[对照测试](verify.py)，已有按列位置取值的调用方需同步调整。
4. 现存旧表的任一修订含重复顶层键，即使后来收到备注，整单仍保留最新订单修订，运单修订和号码均隐藏。不可跳过问题修订再找旧号，也不可将其当成已撤销。核实来源后从可信历史重建再发布。查询不会修改历史，也不能检出上游解析时已丢掉的重复键。

以下调用使用合成订单和本地文件，完整可运行步骤见 [verify_batch.py](verify_batch.py)。在实验目录中使用已准备好依赖的 Python 环境。

```python
from pathlib import Path
from tempfile import TemporaryDirectory
import duckdb
from ingest import apply_batch

with TemporaryDirectory() as tmp:
    path = Path(tmp) / "labels.duckdb"
    with duckdb.connect(str(path)) as db:
        db.execute(Path("schema.sql").read_text())
        db.execute("INSERT INTO orders VALUES ('A')")
    apply_batch(path, [("A", 1, '{"tracking":"000021"}'),
                       ("A", 3, '{"note":"packed"}'),
                       ("A", 2, '{"tracking":null}')])
    with duckdb.connect(str(path)) as db:
        print(db.execute(Path("project.sql").read_text()).fetchall())
```

预期为 `[('A', 3, 2, None, 'CLEARED')]`。第 3 版只改备注，不能把第 1 版号码带回来。

### 重传、竞争与恢复

- 每批独占一个连接和事务。以订单和修订号定位，原文完全相同才记为重传。即使只改空格或转义形式也按冲突处理。若上游会改写 JSON，应另订稳定事件标识和等价规则。不要用无条件覆盖解决同版冲突。
- 同批里哪怕先写了另一单，后续报文错误或同版异文也会回滚。旧视图仍可供核查，但不代表本批已交齐。调用方应暂停这批导出和面单下发，核查后重交完整批次。没有外部批次清单时，单看数据库不能证明没有漏单。
- 两个连接同时写同一修订可能到提交时才报冲突。丢弃失败连接，从新连接重读，原文一致才重试，异文交来源裁决。已经提交但未收到确认时，可原样重交。示例不自动覆盖胜方，也不代做真实撤单。

### 批次实测与核对

2026-12-19，macOS 26.5 arm64、CPython 3.13.7、DuckDB 1.4.4 官方 wheel。仓库根运行 `sh labs/duckdb-shipment-patch-presence/verify.sh`，要求退出码为 0。内存库对照旧表，新表另用临时数据库文件、独立连接和重开读回。预期输出中的两个计数分别是新增行数和重传行数。

```text
legacy: first path value=000021/NULL/000021; A,B,C=DUPLICATE_KEYS; D=000071
rollback: rejected duplicate names, malformed values and unknown order; A=000021 B=000071
reopen: A=4/3/CLEARED B=2/2/000082 retry=0+3 late=1+1 rows=6
race: A/6 clear won; losing batch rolled back B; corrected=1+1 B=000083 rows=9
```

旧表和文件库是两组独立样本。文件库中 A 的第 4 版备注先到，第 3 版撤号和随后迟到的第 2 版旧号按修订还原。A 第 5 版重新签发后，两连接在第 6 版分别写新号和撤号，后开的连接先提交撤号。另一事务提交失败时 B 仍为 `000082`，来源纠正重传后才变为 `000083`。这是同一进程两个真实事务的受控交错。未验证跨进程写入、真实渠道、完整批次交付协议、审批修复、生产数据迁移或 XLSX 导出。

参考 [DuckDB 1.4 JSON 函数](https://duckdb.org/docs/1.4/data/json/json_functions.html)、[聚合函数](https://duckdb.org/docs/1.4/sql/functions/aggregates.html)、[事务](https://duckdb.org/docs/1.4/sql/statements/transactions.html)、[Python JSON 对象成员](https://docs.python.org/3.13/library/json.html#json.loads) 和[场景选型](../../docs/scenarios/shipment-header-pagination.md#tracking-patches)。
