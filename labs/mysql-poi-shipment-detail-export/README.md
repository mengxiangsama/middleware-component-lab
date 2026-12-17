# MySQL + Apache POI：按明细游标完整导出发货 XLSX

**解决什么业务问题？** 主表一页只有几张发货单，却有一张带 25,000 条明细。即使 Excel 只在内存保留最近的行，一次把该单所有明细放进 Java `List`，这个列表仍然很大。只加一次 `LIMIT` 又会漏行。

**怎么使用？** 只要每票一行、需要跨表对账时看[运单直接分页](#waybill-snapshot)。要导出全部发货单，按[主单游标](#parent-pages)每次查一页，处理完再取下一页。每页都保留已授权的账户、仓区和筛选条件。对每个主单按不可变的明细 ID 续查，每批至多 1,024 条，写完本批再取下一批。Apache POI 另用 SXSSF 保留 32 行写入窗口；文件全部写完、工作簿关闭后才交付。两处上限相互独立。

## 最小接入

1. 依赖 `com.mysql:mysql-connector-j:8.4.0` 和 `org.apache.poi:poi-ooxml:6.0.0`；示例用 Java 21 启动。使用独立只读导出连接，不复用业务写事务。示例只用合成账户数据；实际权限从认证上下文获取，不能信任客户端的账户参数。[导出撤权与交付](../../docs/scenarios/shipment-export-filter.md#export-grant-epoch)是另一条控制。
2. 明细表用主键或索引 `(account_id, order_id, line_id)` 匹配查询。示例明细 ID 为正整数，首批游标是 0；每批取最后一行的 `line_id`。相同 SKU 不代表同一业务行，不用 SKU 作游标或去重键。父单为空时本模板写一行空明细；如果模板只允许实际明细行，则跳过父单占位行。
3. 批次依次送进 `SXSSFWorkbook(32)`，不要在循环外再累计一份集合。19 位明细 ID 按文本写，金额以整数分核对。最终 XLSX 先写到同文件系统的独立临时文件，再原子移动到本次生成的私有文件名；发生错误，丢弃本次临时文件，不拿旧导出补齐，也不要发布半份文件。

```sql
SELECT line_id, sku, cents FROM export_line
WHERE account_id = ? AND order_id = ? AND line_id > ?
ORDER BY line_id
LIMIT ?;
```

**怎样选方案？** 小单且有可靠业务上限时，父单页后一次批查最省往返。明细数量可能高度倾斜时用明细游标。若导出合同就是一行一条明细且不需要空父单行，可以在授权条件下直接从明细分页，减少逐单查询；这种一行一票的查询见[百万运单同快照导出](#waybill-snapshot)。慢作业如果必须对账，不宜长时间占着 MySQL 事务，优先评估按不可变发布版本导出。短作业要求途中新增不混进同一份文件时，可像本例把主单与各批放在**同一个** MySQL `REPEATABLE READ` 只读事务里做普通查询；分开按批开启新事务不是同一个快照。用作业截止时间限制事务时长，失败后重跑整个导出；需要跨次复用同一版本时使用可重读的冻结版本，不沿用临时快照的游标。

## 运行与核对

非 root 用户，JDK 21（含 javac）、Python 3 和 pip、curl、xargs。Linux x86_64 另需 dpkg-deb 和 sha256sum，macOS arm64 需 tar 和 shasum。在仓库根目录执行下列命令。

```sh
sh labs/mysql-poi-shipment-detail-export/verify.sh
```

脚本使用独立临时目录、校验固定 JAR、初始化回环 MySQL 测试实例，运行后移除下载、数据库及 Excel。默认从官方分发点获取 MySQL、Connector/J 与 POI，不需要 Docker 或 Maven。想复用已经校验的隔离夹具，Linux 指定 `LAB_MYSQL_ROOT` 和 `LAB_LIBAIO_DIR`，macOS 指定 `LAB_MYSQL_MAC_ROOT`，两者均可另设 `LAB_PYMYSQL_DIR` 和 `LAB_EXPORT_JARS`。脚本仅复制并核对[清单](artifacts.txt)内的 JAR，保留调用方目录。

原三张单用例于 2026-12-15 实测，云端 Debian Linux x86_64、OpenJDK 21.0.13.1、MySQL 8.0.46/InnoDB、Connector/J 8.4.0、POI 6.0.0。三张同账户主单（25,000 条、0 条、3 条）和另一账户的干扰数据：

| 对照 | 单次返回给 Java 的最大明细列表 | XLSX 读回 |
| --- | ---: | --- |
| 一次读该单全部 | 25,000 | 25,003 条实明细 + 1 条空父单 |
| 每单只取一次 LIMIT | 1,024 | 1,027 条实明细 + 1 条空父单，漏 23,976 条 |
| 每单按末尾 ID 续查再写 | 1,024 | 25,003 条实明细 + 1 条空父单，顺序及金额与第一组相同 |

用 XSSF 读回并逐行核对文本 ID、重复 SKU 和整数分；完整结果合计 125,023 分。第一批后另一连接真实提交 999 分的新行，新连接能查到，本份一致性快照不混入。注入第二批前的读取失败后，没有发布文件或遗留暂存件。未测进程强杀、跨文件系统/对象存储、真实身份和渠道、大批并发、JVM 堆峰值或生产容量。XSSF 全量读回仅用于验收，不能用来证明大文件的读取内存上限；SXSSF 行窗口也不限制样式、合并单元格等工作簿整体状态及临时磁盘用量。

官方资料：[MySQL 一致性读](https://dev.mysql.com/doc/refman/8.0/en/innodb-consistent-read.html) · [MySQL LIMIT](https://dev.mysql.com/doc/refman/8.0/en/limit-optimization.html) · [POI SXSSF](https://poi.apache.org/components/spreadsheet/how-to.html#sxssf) · [POI 官方源码](https://github.com/apache/poi)。

<a id="parent-pages"></a>

## 导出全部发货单，为什么表里只有前十张，或单数正确但金额对不上？

**建议把主单和明细分两层查完。** 要下载当前列表页时，一次主单查询足够。要导出筛选范围内的全部发货单时，原例主单查询只执行一次 `LIMIT 10`，用三张单看不出截断。即使每单明细齐全，后面的主单仍不会进入工作簿。若还要求整份文件代表一个时点，短作业用同一只读快照。下面的两页样本中，单看单数、行数、甚至每行的数字是否合法，都发现不了拼接了两版价格。

### 在导出 Worker 接入

- [建表与合成数据](verify.py)使用 `export_order(account_id, order_id)`、`export_line(account_id, order_id, line_id)` 两个复合主键。主单号、行号均为不变的正数，允许跳号。每次查询都带账户，业务筛选和授权在所有主单页上保持一致。示例只有合成账户，无店铺鉴权。若业务要求按时间排序，游标也要携带时间和唯一键，不能照搬这里的单列顺序。
- 复用上面的 JDK、Connector/J 和 POI。按 [Export.java](Export.java) 的方式，在同包代码中调用 `Export.publish(freshPath, account, Export.Mode.KEYSET, Export.NONE)`，传入本次尝试独占的新文件名和服务端确认的账户。实际项目用受控数据源替换夹具的 `connect()`。其余模式均用于对照，`Probe` 只用于试验期间插入提交和异常。
- `Rows.writeAll` 每页最多 10 张，`writeOrder` 换单时把明细游标归零，每批最多 1,024 行。明细写完才推进主单号，空单也推进一次。整批恰好满时继续查，只有该单第一批就空才补一行占位。POI 的 32 行窗口不参与判断是否取完。
- 第一次普通查询建立 InnoDB 快照，后续主单和明细都在同一个 `REPEATABLE READ` 事务、同一物理连接内普通读。取完数据即结束事务，再完成 XLSX 写出、关闭和同文件系统原子移动。不要跨用户请求持有事务。

```sql
SELECT order_id FROM export_order
WHERE account_id = ? AND order_id > ?
ORDER BY order_id LIMIT ?;
```

### 核对两页与回滚

从仓库根执行，无需手动建库。脚本会用 XSSF 重新打开文件，[逐行断言](PageChecks.java)检查列数、文本类型、主单号、19 位行号、SKU、金额和顺序，最后删除本次工作簿及临时实例。

```sh
sh labs/mysql-poi-shipment-detail-export/verify.sh
```

2026-12-17，macOS 26.5 arm64、OpenJDK 21.0.5、MySQL 8.0.46 InnoDB 回环 TLS、Connector/J 8.4.0、POI 6.0.0、CPython 3.13.7、PyMySQL 1.1.2。全新下载依赖运行一次，复用校验过的依赖运行三次，四次读回相同。本次未在 Linux 重跑。两个账户各有同样的 20 张单，每页 10 张，第 11 张恰好有 1,024 条明细，第 20 张为空。第 10 张写完后，另一连接一次提交四项变更，将 91 号的 1 分改为 101 分，278 号的 12 分改为 200 分，删除 295 号的 13 分，新增 296 号的 707 分。

| 读回结果 | 主单 | 实明细 / 空单 | 金额（分） | 核对重点 |
| --- | ---: | ---: | ---: | --- |
| 只查一页主单 | 10 | 10 / 0 | 55 | 漏掉后十张 |
| 两层续查，READ COMMITTED | 20 | 1,042 / 1 | 12,325 | 91 仍是 1 分，278 已是 200 分。该组合从未一起提交 |
| 两层续查，REPEATABLE READ | 20 | 1,042 / 1 | 11,443 | 91 和 278 都是旧价，295 在，296 不在 |
| 新连接从头重跑 | 20 | 1,042 / 1 | 12,425 | 91 和 278 都是新价，296 替换 295。再读上一份仍为 11,443 分 |

第二页第一张单写完后注入 `IOException`，本次目标路径不存在，未留下 `.part`。重试从主单第一页重读，新文件可能不同。无主单的账户只有表头。命令成功时可核对以下关键输出和原三张单的 `exact cents=125023`。

```text
PASS one parent page: 10 orders, 10 details, 55 cents
PASS READ COMMITTED: 20 orders, 12325 cents; 91=1, 278=200, 296 replaces 295
PASS snapshot: 20 orders, 1042 details + 1 empty, 11443 cents; 91=1, 278=12, 295 kept
PASS failed after 1024 details on page two: no final file or staged part
PASS new snapshot: 20 orders, 1042 details + 1 empty, 12425 cents; 91=101, 278=200, 296 replaces 295
PASS account with no orders: header only
```

**重试边界。** 读明细或向工作表追加行失败时，回滚尚未结束的读事务。若写最终文件失败，读事务已经结束。两种情况都放弃临时文件。生成成功但交付回执丢失时，先按任务核对已发布文件。多个 Worker 需要另做任务认领与唯一发布裁决，原子移动只负责单次文件可见性。若要求原样重下、作业跨进程或数据超过单张工作表容量，需要留存成品、固定可重读的数据版本或设计拆表。未测试这些能力，也未测试掉电、对象存储、生产授权或多机并发。

[MySQL 一致性读](https://dev.mysql.com/doc/refman/8.0/en/innodb-consistent-read.html) · [LIMIT 与排序](https://dev.mysql.com/doc/refman/8.0/en/limit-optimization.html) · [复合索引](https://dev.mysql.com/doc/refman/8.0/en/multiple-column-indexes.html) · [POI 流式工作簿示例](https://github.com/apache/poi/blob/REL_6_0_0/poi-examples/src/main/java/org/apache/poi/examples/xssf/streaming/Outlining.java)

<a id="waybill-snapshot"></a>

## 百万运单分表后，总行数和包裹数都对，怎么还会错单？

**解决什么业务问题？** 发货对账要求每票一行，文件里的运单号、仓库、包裹数必须来自同一时点。导出首批后，操作员改了已读运单的仓库，又在未读范围撤掉一票、补回同件数的一票。只看总数发现不了新旧拼接。

**建议怎么使用？** 能在有限时间内完成两次查询和写出的任务，用一个账户、一条只读连接、一个 InnoDB `REPEATABLE READ` 事务。第一次按顺序流式计算核对依据，第二次按唯一键分批写入临时工作簿。关闭事务后再读回全部页签，一致才开放下载。[发货场景及替代方案](../../docs/scenarios/shipment-header-pagination.md#waybill-snapshot)

- **要一行一票**，直接读运单表。要求保留空主单或核对每单费用时选[主单与明细两层分页](#parent-pages)。本例允许同一主单的运单跨表，未验证按主单整组换表。
- **已有稳定输入**，只需处理工作表容量时可直接[写出 XLSX](../apache-poi-shipment-export/README.md#xlsx-rollover)，省掉一次全量查询和读回。若作业太长，先评估冻结可重读的版本，避免长事务占用连接并延长旧版本保留时间。小批原件重下见[冻结与唯一发布](../../docs/scenarios/shipment-header-pagination.md#frozen-xlsx-retry)，该小批存储方式未验证百万行。

### 接入与校验

1. 在导出 Worker 接入 [SnapshotExport.export](SnapshotExport.java)。传入服务端授权的账户与本任务独占的目标路径。示例的 [Export.connect](Export.java) 只面向脚本创建的临时实例，项目接入时换成独立只读数据源。使用 [SnapshotChecks.seed](SnapshotChecks.java) 的表结构，主键为 `(account_id, id)`，ID 为正、唯一且不变，20 位运单号按文本读取。库里只存测试数据。
2. 第一次普通查询建立快照，按同一账户 `ORDER BY id` 读取全量三列。Connector/J 8.4.0 在只读、只向前的结果集上设置 `Integer.MIN_VALUE` 流式取数，全部消费并关闭后再执行第二次查询。核对依据独立于分页循环，避免循环自己漏行却同时算出“正确”总数。
3. 第二次按下方语句续查，首批从 0 开始，每批最多 4,096 条。参数依次是账户、上批最后实际 ID、批量上限。ID 有空洞也继续取，不用已写行数当游标。每批交给 [ShipmentSheet](../apache-poi-shipment-export/src/main/java/io/github/middlewarelab/poishipment/ShipmentSheet.java) 的 8 行窗口，每表 1,048,575 条明细加表头。两个边界彼此独立。
4. 在同一文件系统的私有目录写完并关闭工作簿，再结束只读事务。[ShipmentReader](../apache-poi-shipment-export/src/main/java/io/github/middlewarelab/poishipment/ShipmentReader.java) 用 POI 和 StAX 按页签顺序读回，核对表名、表头、行列坐标、单元格类型与容量，再计算行数、包裹总数和有序字段摘要。只接受本例生成的三列模板。
5. 两次都逐行用 Java `DataOutputStream.writeUTF` 分别写入原运单号和仓库，再用 `writeInt` 写包裹数，连续计算 SHA-256。摘要覆盖交付字段及其顺序，不含内部 ID、表头或 ZIP 元数据。它能核对文件内容，无法证明共同使用的筛选条件正确、源数据本身无误或文件字节相同。

```sql
SELECT id, waybill, warehouse, parcels FROM dispatch
WHERE account_id=? AND id>? ORDER BY id LIMIT ?;
```

**失败与重试。** 摘要不符或读取中断时不交付。丢弃本次临时文件，重试用新连接从头取数，新快照可能已变。最终发布依赖支持硬链接的本机目录，`Files.createLink` 不覆盖同名目标。重复执行、发布后断线或清理异常时，先按任务、账户、版本与已存摘要核查现有成品，不能仅凭文件存在返回成功。任务登记、授权复核与崩溃遗留文件回收需由业务系统负责。

### 复现并核对

从仓库根目录以普通用户运行。需要 JDK 21、Python 3 和 pip、curl、tar、shasum 或 sha256sum。沿用 [启动脚本](verify.sh)、[依赖校验清单](artifacts.txt) 和 [隔离实例与测试入口](verify.py)，自动运行原分页回归，再运行新实验。测试 JVM 堆上限 384 MiB，保留足够磁盘供临时数据库、SXSSF 刷盘和成品使用。脚本退出时清理测试实例和文件。

```sh
sh labs/mysql-poi-shipment-detail-export/verify.sh --snapshot
```

2026-12-18，macOS 26.5 arm64、JDK 21.0.5、MySQL 8.0.46 InnoDB 回环 TLS、Connector/J 8.4.0、Apache POI 6.0.0、Python 3.13.7、PyMySQL 1.1.2。账户 42 有 1,048,577 票、2,621,442 件，账户 43 有相同行号和运单号的干扰行。第一批读完后，另一连接一次提交三项变化，首票仓库从 east 改为 west，撤掉 ID 1,048,576，补入 ID 1,048,578，件数不变。每次对照都从相同的初始数据开始。

| 核对对象 | 首票仓库 | 第二张表的两个 ID | 结果 |
| --- | --- | --- | --- |
| READ COMMITTED 对照 | east | 1,048,577 和 1,048,578 | 行数、件数都对，有序摘要不同，拒绝发布 |
| 同连接 REPEATABLE READ | east | 1,048,576 和 1,048,577 | 保留旧版本，第一表装满，第二表两条 |
| 更正后取末批前抛出异常 | — | 已写第二表首条 | 没有新成品或暂存目录，先前成品仍在 |
| 新连接从头重试 | west | 1,048,577 和 1,048,578 | 新版本核对通过，重读旧成品仍是旧摘要 |

表中的 ID 是用合成运单号反查的内部序号。更正后第 1,048,576 行的实际 ID 为 1,048,577。[独立预期序列与故障注入](SnapshotChecks.java)按确定的数据规则推导三个版本，核对数据库、读回结果和目录内容。命令末尾应看到以下输出。

```text
PASS source: 1048577 waybills, 2621442 parcels, separate account 43
PASS READ COMMITTED: same counts, old first + new tail rejected; no file, sha256=41fdcadeb87a55cd99ebf758aa0510b62747b44bed88c87720e07e0c674f00dc
PASS REPEATABLE READ: 1048575 + 2 rows, east, tail 1048576/1048577, sha256=76c00512268030440446d1cc421e21e02842312a02a706fef0f871d226852971
PASS batch failure after 1048576: no new file or stage
PASS new snapshot: west, tail 1048577/1048578, first intact, sha256=b9be786d4a9a50e2a27b073367f834824d3a21539b43c0ea2a255e9ae1c9d599
XLSX and POI spool removed
temporary instance removed
```

这里只验证单机合成数据，未测试多库快照、生产权限、桌面 Excel、对象存储、进程强停后恢复或吞吐上限。

[InnoDB 一致性读](https://dev.mysql.com/doc/refman/8.0/en/innodb-consistent-read.html) · [Connector/J 流式读取限制](https://dev.mysql.com/doc/connector-j/en/connector-j-reference-implementation-notes.html) · [POI 6.0.0 流式写示例](https://github.com/apache/poi/blob/REL_6_0_0/poi-examples/src/main/java/org/apache/poi/examples/xssf/streaming/Outlining.java) · [POI 按页签读取](https://github.com/apache/poi/blob/REL_6_0_0/poi-examples/src/main/java/org/apache/poi/examples/xssf/eventusermodel/XLSX2CSV.java)
