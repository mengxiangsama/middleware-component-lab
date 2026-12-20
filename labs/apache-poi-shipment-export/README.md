# Apache POI SXSSF + Java 流式导出发货明细

## 项目中解决什么问题

运营导出某天的发货明细时，需要逐条写入运单号、仓库和包裹数。Apache POI 的 `SXSSFWorkbook` 保留一个可访问的行窗口。持续追加新行时，较早的行写入磁盘临时文件，最终一起写进 XLSX。业务可以把按需读取的记录迭代器接到写入端。下方单表示例要求每表不超过 1,048,575 条明细。行数不确定时直接看[超过单表上限的分表写出](#xlsx-rollover)。同一主单不能拆给两个页签时看[按主单整组换表](#xlsx-whole-shipment)。

## 怎么一起用

1. 加入 Maven 依赖 `org.apache.poi:poi-ooxml:6.0.0`，用 `new SXSSFWorkbook(8)` 创建工作簿，窗口设为 8 行。
2. 创建工作表和表头，按递增行号写入每条运单的字段。窗口超出上限后，`getLastFlushedRowNum()` 可以看到最后一个已刷到磁盘的行号，那些行会从 `getRow()` 的可访问范围移出。
3. 用 `workbook.write(outputStream)` 写出 XLSX。用 try-with-resources 关闭输出流和工作簿。POI 6.0.0 的 `close()` 会清理工作簿的临时文件。

窗口控制的是写入过程中保留的可访问行。数据量增加时，磁盘临时文件也会增长。实验在测试专用目录观察刷盘文件，再用 `XSSFWorkbook` 读回生成的 XLSX。

## 运行与验证

在仓库根目录使用 JDK 17 执行。

```bash
./mvnw -B -ntp -f labs/apache-poi-shipment-export/pom.xml clean test
```

在 macOS ARM64、JDK 17.0.16、POI 6.0.0 实测如下。

- 写入 250 条运单和 1 行表头后，最后刷出的行索引是 242，从 0 开始计数。写入端读不到第 1 行和第 242 行，仍能访问第 243 行和最后一行。
- 写入过程中有 1 个包含数据的磁盘临时文件，关闭 SXSSF 后临时文件数为 0。
- XSSF 从最终文件读到 251 行，表头和 250 条运单都在。首条 `SHP-1` 来自 `east`，包裹数为 2，末条 `SHP-250` 来自 `west`，包裹数为 3。

参阅 [Apache POI 6.0.0 发布说明](https://poi.apache.org/changes.html)、[SXSSF 行窗口用法](https://poi.apache.org/components/spreadsheet/how-to.html#sxssf) 和 [SXSSFWorkbook 6.0 API](https://poi.apache.org/apidocs/6.0/org/apache/poi/xssf/streaming/SXSSFWorkbook.html)。

<a id="xlsx-rollover"></a>

## 全量运单超过一张工作表，怎样完整交付一个 XLSX？

**解决什么业务问题？** 仓库按运单对账，要求每行有原始运单号、仓库和包裹数。Excel 每张工作表最多 1,048,576 行。留一行表头后，第 1,048,576 条明细必须换表。SXSSF 的行窗口只影响写入时保留多少行，调大它无法提高表容量。

**建议怎么使用？** 接收方会读取全部页签时，在导出 Worker 用 [`ShipmentSheet.writeOnce`](src/main/java/io/github/middlewarelab/poishipment/ShipmentSheet.java) 逐行写出。小表且行数有可靠上限时，保留上面的单表 `appendTo`。下游只认第一张表时，应先约定分文件交付和清单核对，本例未验证这种交付。先区分[源数据少查一页、表容量不足与原件重下](../../docs/scenarios/shipment-header-pagination.md#xlsx-rollover)。

### 从查询结果接到写入端

使用 [pom.xml](pom.xml) 中的 `org.apache.poi:poi-ooxml:6.0.0`。传入已授权、顺序稳定、每次按需读取的 `Iterable<ShipmentSheet.Shipment>`。给每个导出版本分配唯一目标路径，父目录须受信任、已存在且支持硬链接。下载接口只暴露已登记的最终文件。

将 `io.github.middlewarelab.poishipment.ShipmentSheet` 导入项目，在能处理 `IOException` 的 Worker 方法中调用。

```java
var rows = java.util.List.of(new ShipmentSheet.Shipment("00012345678910000001", "east", 2));
new ShipmentSheet().writeOnce(java.nio.file.Path.of("delivery-42.xlsx"), rows);
```

1. 示例中每条运单写一行。真实大批次用游标供数，别先收集成列表。把原号作为字符串传入，转成浮点数后再转回文本无法找回前导零和精度。写入端按输入顺序原样保留各行，上游负责筛选、查全和确定是否重复。
2. 表头写在索引 0。当前表满后收到下一条才刷出旧表剩余行、建新表和重写表头，数据从索引 1 继续。换表只重置表内行号，数据源不回退。无数据保留一张带表头的表。窗口为 8 行，启用临时文件压缩，仍需为临时数据和成品留出磁盘。
3. 在同目录写唯一的 `.part`，关闭流和工作簿后用 `Files.createLink` 创建最终文件名，最后删除自己的临时名。读源失败则丢弃这次尝试，重试时重新打开同一版本的数据从头生成。目标已存在时拒绝覆盖。名称冲突、回执丢失或链接成功后清理失败时，先核对任务、版本和成品摘要，不能直接认定是同一份。文件系统不支持硬链接就报错。没有实现任务登记、摘要存储或进程崩溃后的孤儿文件回收。

### 运行和验收

在仓库根目录用 JDK 21 和 Maven Wrapper 执行。默认命令只跑小样本，下面的命令还会实际生成并读回两份百万行文件。384 MiB 是测试 JVM 的堆上限。测试目录由 JUnit 回收。

```sh
./mvnw -B -ntp -f labs/apache-poi-shipment-export/pom.xml -Dshipment.full=true -DargLine=-Xmx384m clean test
```

[ShipmentRolloverTest](src/test/java/io/github/middlewarelab/poishipment/ShipmentRolloverTest.java) 复用 [ShipmentReader](src/main/java/io/github/middlewarelab/poishipment/ShipmentReader.java)，用 POI `XSSFReader` 按工作簿顺序打开每一张表，再用 JDK StAX 流式检查行号、单元格坐标、类型、表头和全部三个字段。运单号是带前导零的 20 位文本。跨表逐条按全局序号比较，可以发现用上表末行替换下表首行造成的等量错单。

2026-12-18，macOS 26.5 arm64、JDK 21.0.5、Maven 3.9.11、POI 6.0.0。直接写索引 1,048,576 抛出 `IllegalArgumentException`。分表后结果如下。

| 输入明细 | 读回结果 |
| ---: | --- |
| 0 到 5，每表限 2 条 | 空结果只有表头。4 条正好两表，5 条分成 2、2、1 |
| 1,048,575 | 仅 `shipments`，含表头共 1,048,576 行 |
| 1,048,577 | `shipments` 装满，`shipments-2` 有表头与最后两条。两个页签的明细合计与顺序均正确 |

```text
PASS capacity=2 rows=0..5 header-only, exact fills and three sheets
PASS XLSX 1048575 details, one header, no empty tail sheet
PASS XLSX 1048575 + 2 details, two headers, all 1048577 text IDs and parcels
PASS second sheet interrupted: no final or part; retry=4
PASS two writers: one winner, no mixed rows, retry preserved bytes
```

小样本另验第二张表写完首条后读取下一条失败，目标和临时名均不存在，重跑读回 4 条。两个线程各写不同仓库的 5 条数据到同一路径，只有一份发布成功，再次写入未改变原文件字节。完整命令 5 项通过，含原 250 条回归。只验证本机 POI 与合成数据，该单组件实验未接 MySQL、桌面 Excel、网络盘、对象存储或断电恢复。另见[百万运单 MySQL 实际联调](../../docs/scenarios/shipment-header-pagination.md#waybill-snapshot)，验证中途更正、等量换单与成品摘要。

[Excel 行数规格](https://support.microsoft.com/en-us/office/excel-specifications-and-limits-1672b34d-7043-467e-8e27-269d656771c3) · [POI 6.0.0 表容量](https://github.com/apache/poi/blob/REL_6_0_0/poi/src/main/java/org/apache/poi/ss/SpreadsheetVersion.java) · [SXSSF 官方示例](https://github.com/apache/poi/blob/REL_6_0_0/poi-examples/src/main/java/org/apache/poi/examples/xssf/streaming/Outlining.java) · [事件读取示例](https://github.com/apache/poi/blob/REL_6_0_0/poi-examples/src/main/java/org/apache/poi/examples/xssf/eventusermodel/XLSX2CSV.java) · [JDK Files.createLink](https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/nio/file/Files.html#createLink%28java.nio.file.Path,java.nio.file.Path%29)

<a id="xlsx-whole-shipment"></a>
## 一张发货单的所有运单必须在同一页签

**解决什么业务问题？** 门店把发货工作簿按页签交给不同仓管复核。上一张表还能写一行，下一单有两票，必须让两票一起到新表。即使两票的明细 ID 与上一单相同，也要按各自主单核对。尚无运单的主单要保留，找不到主单的运单要阻止交付。

**建议怎么使用？** 已有本机 SQLite 发货库，允许用空余行换取整单交付时，在导出 Worker 先查每单行数。对每个主单只决定一次页签。能按票独立复核时用[逐行方案](#xlsx-rollover)，省下一次统计。要冻结多个来源或交付原件时，先对照[快照与重试的选型边界](../../docs/scenarios/shipment-header-pagination.md#xlsx-whole-shipment)。

### 接入现有发货库

1. 使用 JDK 21、[POI 6.0.0 和 Xerial SQLite JDBC 3.53.4.0](pom.xml)。本模块只在测试中加载 JDBC 驱动，应用接入时把驱动放进运行时依赖。输入是已有的本机 WAL 文件，已有进程负责写入。[测试夹具](src/test/java/io/github/middlewarelab/poishipment/GroupedShipmentExportTest.java)的 `setup` 给出两张 STRICT 表、复合主键及 WAL 设置，`seed` 提供合成数据。实际使用前验证字段类型、主键顺序和账号授权。
2. 调用 [GroupedShipmentExport.writeOnce](src/main/java/io/github/middlewarelab/poishipment/GroupedShipmentExport.java)。在 Worker 导入 `io.github.middlewarelab.poishipment.GroupedShipmentExport`。传入库文件路径、已授权的正整数账户 ID 和受信任目录内的全新目标名。示例假设一个账户导出全部发货单。若加日期或仓库过滤，明细查询也要限定到同一批主单，另行确定孤立运单的核查范围。

```java
// 在能处理 SQLException 和 IOException 的 Worker 中
GroupedShipmentExport.writeOnce(database, authorizedAccountId, target);
```

3. JDBC 以只读模式打开文件，确认 WAL，在同一连接和事务里先按主单统计，再打开有序明细游标。主单按账户和主单号关联运单，用 `COUNT(w.line_id)` 让无运单的主单得到 0。用 `COUNT(*)` 会误把左连接产生的空行算成一票。明细按主单号、单内明细 ID 递增，二者都要求正整数。源表在每个账户内应有唯一主单号，每个主单内有唯一明细 ID。
4. 每表容量为 1,048,575 条，另留一行表头。每单需要 `max(1, 票数)` 行，超过整表容量就拒发，超过余量就刷出旧表并新建页签，刚好放得下时原表继续写。游标不会因换表回退。SXSSF 窗口为 8 行，写完每组无需保留整组数据。读事务在组装 XLSX 压缩包前结束。统计和排序仍有开销，长读事务可能妨碍 WAL 回收，需要为 WAL、临时文件及成品留磁盘空间。
5. 主单号、仓库、明细 ID 和运单号按文本写入，包裹数为正整数。无运单时仅前三列，明细 ID 列标记“无运单”。完全没有主单和运单时只交付表头。每行一票的旧三列读回器要求非末表写满，这里的五列工作簿允许表尾留空，需用下方分组测试核对。

### 失败与重试

- 单组超过上限时扩大行窗口无效。先协商允许拆单，或改用其他介质。明细缺失、归属或次序异常、孤立票、空运单号和非法件数均中止写出。两份查询都缺失的源数据需另有权威清单才能发现。
- 先写同目录唯一的 `.part`，关闭工作簿后用硬链接创建目标，最后清理临时名。文件系统须支持硬链接。先发布成功的文件保留，另一写者收到 `FileAlreadyExistsException`。并发胜出顺序不能证明业务版本新旧。链接已创建但删临时名失败时也可能抛错，先核对目标、任务版本及摘要。强停后的临时文件回收和登记不在示例内。
- 文件不存在且输入已修复时可以从头重试。重试读取新快照，不承诺复原旧版。要原样重下就保留已核验成品。下面的读回核对由测试执行，写出方法本身不自动验收成品。生产下载若以读回通过为条件，应先写私有目录，核对后才登记为可下载。

### 运行与证据

在仓库根执行。测试创建临时 SQLite 库和本地工作簿，不访问业务库。第一条单跑分组，第二条包含原三列导出回归。两条都要传 `-Dshipment.full=true` 才会运行百万行用例。384 MiB 为测试 JVM 堆上限。

```sh
./mvnw -B -ntp -f labs/apache-poi-shipment-export/pom.xml -DargLine=-Xmx384m \
  -Dlog4j.provider=org.apache.logging.log4j.simple.internal.SimpleProvider \
  -Dtest=GroupedShipmentExportTest -Dshipment.full=true clean test
./mvnw -B -ntp -f labs/apache-poi-shipment-export/pom.xml -DargLine=-Xmx384m \
  -Dlog4j.provider=org.apache.logging.log4j.simple.internal.SimpleProvider \
  -Dshipment.full=true clean test
```

**2026-12-20 实测**　macOS 26.5 arm64、JDK 21.0.5、Maven 3.9.11、POI 6.0.0、SQLite 3.53.4、Xerial JDBC 3.53.4.0。使用本轮独立 Maven 目录，依赖准备后加 `-o`。分组 6 项通过，整个模块 11 项通过，均无跳过。小样本用 XSSF 读回，百万行通过 XSSFReader 和 SAX 按页签逐行核对单元格坐标及五列值。

| 输入与故障 | 读回或交付结果 |
| --- | --- |
| 实际容量，A 有 1,048,574 票，B 有 2 票，单内明细 ID 均从 1 开始 | 第一表剩 1 行，第二表两票均属 B。核对两份表头、19 位主单号、仓库、明细 ID、20 位带前导零的运单号和件数，排除另一账户同号记录。 |
| 为 A 再加两票，单组达 1,048,576 条 | 整份拒发，只剩首次成功的成品。另在容量 3 时验证超限发生在第二单也不发布。 |
| 容量 3，A、B 各两票，C 为空单 | 第一表两行，第二表 B 两行加 C 一行，正好装满，无空尾表。 |
| 读到首组计数后，另一连接提交 B 第 2 票换号 | 原快照仍是 `00000000000000000002`，新任务得到 `000099`。行数不变。另验旧任务停在首读，另一任务先交付 `000088`，旧任务恢复后不能覆盖。 |
| 第二表末票件数为 0，或存在排在最前、最后的孤立票 | 三次错误均无目标文件、无残留临时名。修正后重做成功。 |

```text
GROUP readback: A=1048574 | B=2, 1048576 rows, 2 headers, all five columns verified
GROUP single shipment=1048576 refused, only original file remains
GROUP stale worker: first publisher kept B/2=000088, late snapshot refused, no part
```

另用独立 Worker 调用上方入口。手工混入 Maven 插件依赖后，Commons IO 2.11.0 先加载，调用 `UnsynchronizedByteArrayOutputStream.builder()` 报 `NoSuchMethodError`，没有成品。改用项目解析出的运行依赖（含 Commons IO 2.22.0 和 SQLite 驱动）后，用 ZIP 和 XML 另行核对两票及一张空单。应用应按项目依赖打包，避免把整个 Maven 缓存加入类路径。

仅验证本机单库、同 JVM 独立连接和本机文件系统。未验证多库冻结、MySQL 整组导出、桌面 Excel、真实权限、断电恢复或对象存储。

[SQLite 快照隔离](https://www.sqlite.org/isolation.html) · [COUNT 语义](https://www.sqlite.org/lang_aggfunc.html) · [JDBC 示例](https://github.com/xerial/sqlite-jdbc/tree/3.53.4.0#usage) · [POI 表容量](https://github.com/apache/poi/blob/REL_6_0_0/poi/src/main/java/org/apache/poi/ss/SpreadsheetVersion.java) · [SXSSF 行窗口](https://poi.apache.org/components/spreadsheet/how-to.html#sxssf) · [事件读回示例](https://github.com/apache/poi/blob/REL_6_0_0/poi-examples/src/main/java/org/apache/poi/examples/xssf/eventusermodel/XLSX2CSV.java)
