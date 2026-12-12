# Apache POI：显示同样是 000123，只有文本格可当发货行号

## 解决什么问题，怎么使用

供应商的运单行号必须逐字保留，例如 `000123-1`。Excel 样式能把数值 123 显示为 000123，公式缓存也能存相同文字。只读取格式化文字无法证明原值是文本；若号码原先是超长数值，还可能早已损失精度。对约定为文本的列，用 POI 检查原始类型，再取字面量，不从格式猜编号。

需要 JDK 21、支持 `--parallel` 的 curl 和 Maven Central 网络。从仓库根目录执行：

```sh
sh labs/poi-shipment-literal-id/verify.sh
```

脚本在临时目录下载 POI 6.0.0，写真实 XLSX 后对照 SAX 格式化读和 XSSF 类型读，退出删除 JAR 与样例表。

## 在哪里接入

1. 在模板约定里区分订单号和行号，声明 ID 列为文本并保留前导零和后缀。按表头位置取列，先判断缺格，再查 `getCellType()`。小文件可用 `XSSFWorkbook`，限制上传体积和行数。
2. 对字面文本字段，只接受 `CellType.STRING` 并检查业务格式；数值、公式、失败/空值按源地址报明原因。不要用 `DataFormatter` 的结果、重新设置单元格样式、或运行公式来修补外部数据。缓存是已保存的派生值，这里不把它当原始 ID。
3. 大表用事件解析时，POI 的 `SheetContentsHandler.cell` 只给地址、格式化文字和评论。若仍有同一合同，保留工作表 XML 的源类型和公式标记，不能仅凭回调判断；这个例子不提供生产大表解析器。
4. 先校验再调用数据库；不把行号转换成 Long。需要联合表头时另保留父订单字段，不靠去掉后缀猜主键。

## 如何核对

| 原始单元格 | SAX 格式化文字 | 仅字面文本合同 |
| --- | --- | --- |
| A2 文本 | 000123 | 接收 |
| A3 数值 123、格式六个零 | 000123 | 拒绝 A3：数值型 |
| A4 公式、已缓存文本 | 000123 | 拒绝 A4：公式 |
| A5 文本 | 000123-1 | 原样接收 |
| A6 不存在 | 无回调 | 拒绝 A6：缺失 |

测试使用自建常量公式生成缓存，仅用于造样例。导入分支不执行公式。未验证实际供应商表、工作簿大小或写库。

[POI 事件读取](https://poi.apache.org/components/spreadsheet/how-to.html#xssf_sax_api) · [POI 6.0.0 SAX 回调源码](https://github.com/apache/poi/blob/REL_6_0_0/poi-ooxml/src/main/java/org/apache/poi/xssf/eventusermodel/XSSFSheetXMLHandler.java)

<a id="mysql-import"></a>

## 把发货表写进 MySQL，怎样避免串单、重复或半批落库？

**先校验全部字面文本，再用供应商、订单号、发货行号做联合唯一键。** 同一来源、同一订单下的 `-1` 和 `-2` 是两条不同发货行，不从行号猜父订单。运单也是字符串，前导零是值的一部分。

- **上传端**：使用固定的 `Shipments` 工作表和三个表头 `order_reference`、`shipment_line_reference`、`tracking_reference`。POI 的 `getCellType()` 必须是 `STRING`；本例允许 ASCII 字母、数字、下划线、连字符，保留大小写和零，不用显示值、公式缓存或 `Long.parseLong`。实际服务从授权上下文取供应商，不信表格里的身份。
- **落库端**：用与来源合同一致的字符串列和比较规则。本例用 `VARCHAR ... ascii_bin` 和 `PRIMARY KEY(supplier,order_ref,line_ref)`；插入命中唯一键时锁读原行，核对运单。相同算重放，改了就拒绝并回滚整批；不使用 `INSERT IGNORE` 或自动覆盖。这个约定不代替合法改运单的单独业务流程。
- **核对**：用新连接逐个查原始字符串和条数。原文件已经把号变成非文本或损坏时，改显示样式不会恢复数字，请从可信源重新导出。应用另做上传限额、压缩安全和行权限，本例只负责小表合同与落库，不转发运单或触发外部发货。

用上面的 POI / JDK 环境，另需非 root Linux x86_64、Python 3 / pip、dpkg-deb、sha256sum。脚本下载固定 MySQL/Connector/J、启回环 TLS 实例、生成临时 XLSX 测试，不需要 Docker 或真实仓库账号。

```sh
sh labs/poi-shipment-literal-id/verify.sh --mysql
```

验收：真实 XLSX 里订单 `2900000000000000001` 的两条行号 `2900000000000000001-1`、`2900000000000000001-2` 分别保留运单 `000123`、`123`；不同订单可有相同的行引用，不同供应商的数据也不共键。同表重传新增 0、重放 3；后行改运单冲突时，前一条新行也回滚。把最后一格分别换成同样显示为 `000123` 的数值格、公式格或缺失格，都在 C3 拒绝，库中原记录不动；修正后新增 1、重放 1，最终 5 条。2026-12-09 托管 Debian Linux x86_64 / OpenJDK 21.0.13.1 / POI 6.0.0 / JDBC 8.4.0 / MySQL 8.0.46 InnoDB 实测。没有实际供应商样表、大文件续传、跨库、真实发货或并发压测。见 [POI 单元格读取](https://poi.apache.org/components/spreadsheet/quick-guide.html#Getting+the+cell+contents)和 [MySQL InnoDB 锁定读](https://dev.mysql.com/doc/refman/8.0/en/innodb-locking-reads.html)。

<a id="duplicate-headers"></a>

## 两列都叫「订单编号」，为什么不要按第一个命中导入？

**拒绝有歧义的文件，把两格坐标告诉操作员。** 如果外部格式有版本且能核实固定列的含义，可以为那个版本另写适配器；未核实前不要以同名列的先后猜测父订单或发货行。尤其不要删掉 `-1`、`-2` 来让数字解析通过，这会把同单两行变成一个编号。

[导入器](ImportMysql.java)增加了一个显式选择的合成中文模板，一行标题，第二行必须为「订单编号、发货行号、运单号」。这里是固定合同，不凭上传内容猜供应商或模板。先扫第二行的全部非空文本表头，再校验名称及其位置。表头重复先报告首处和重复处，然后退出；全部数据行也通过原始类型、字面值校验后，才进入 MySQL 事务。需要从字符串找到系统 Long 主键时，另做有明确映射的查询，不把外部号本身转换成 Long。

```sh
sh labs/poi-shipment-literal-id/verify.sh --mysql
```

| 合成输入 | 核对结果 |
| --- | --- |
| A2、B2 都是「订单编号」，下面两行均有效 | 报 `发货明细!B2`，指出首处 `发货明细!A2`；数据库不变 |
| 表头修正，但第二条的 19 位行号存在 B4 数值格 | 报 B4 为数值型；连第一条有效行也不落库，不尝试恢复数字 |
| 两个长行号都是文本，以 `-1`、`-2` 结尾 | 分别保存运单 `000042`、`000043`，新增 2；重传新增 0、重放 2 |

2026-12-10 在托管 Debian x86_64、JDK 21、POI 6.0.0、Connector/J 8.4.0、MySQL 8.0.46 的真实 XLSX 到回环 TLS 验证。此处未复现真实聚米原件或 EasyPOI Bean 映射，也不证明其他供应商同名列可以安全导入。未验证多文件上传、外部承运商写入或大批量并发。参考 [POI Cell 类型接口](https://poi.apache.org/apidocs/6.0/org/apache/poi/ss/usermodel/Cell.html)。

<a id="multipart-single-workbook"></a>

## 一次上传两张发货 Excel，为什么接口可能只处理了第一张？

**若产品约定一次只导入一份，先看请求里实际收到了几份文件，再调用导入器。** Spring 的 `getFileMap()` 是每个字段名一个文件，同名的第二份会被折叠；不同字段名能保留两个键，但在循环内直接返回成功仍只访问第一份。只把 `return` 挪出循环，不能解决同名文件折叠，也没有定义失败后的业务结果。

1. **上传入口**：将合同定为一个非空、名为 `file` 的文件。用 `getMultiFileMap().values()` 中各列表长度相加取得整个请求的文件数，再以 `getFiles("file")` 校验字段。普通表单文本不算文件。零份、两份（无论同名或异名）、错字段、空内容一律在读 Excel 或写库前拒绝。Servlet 注册处设置文件和请求大小上限；文件名不当作磁盘路径。
2. **POI 与 MySQL**：一份通过请求校验才交给既有 [文本模板导入器](ImportMysql.java)。POI 校验整个工作簿，MySQL 事务按来源、订单号和发货行号入库。返回处理的文件数、新增行数和重放行数。生产必须从已认证上下文确定来源；本例固定合成来源，仅监听回环地址。
3. **如果业务确实要一次多文件**：收集全部文件，明确到底要整批全成全退，还是逐文件提交并报告每份结果。前者要先校验所有文件，再把行合并进同一个业务事务，不能循环调用现有“每份自己提交”的入口；后者要为每份返回成功、失败及可安全重试的标识。两种批处理合同均非本例实测。

```sh
sh labs/poi-shipment-literal-id/verify.sh --upload
```

真实 HTTP 请求通过 Tomcat 的 Servlet multipart 解析器和 Spring `StandardServletMultipartResolver`。同名两份的实际文件数是 2，旧扁平 Map 只有 1 项；不同字段两份的 Map 有 2 项，但模拟旧的提前返回只访问 1 项。这是只读对照，不导入文件。

| 请求 | HTTP / 底层业务结果 |
| --- | --- |
| 只传文本、两个同名文件、两个异名文件、一个错字段、一个空文件 | 400；未调用导入器，MySQL 0 行 |
| 一份有类型错误的 XLSX | 422；调用导入器，但校验拒绝，MySQL 0 行 |
| 一份合法 XLSX，含同一订单的两条发货行 | 200；新增 2，回读号码 `000042`、`000043` |
| 重传同一份合法 XLSX | 200；新增 0、重放 2，MySQL 仍只保留两行 |

**版本与限制：** 2026-12-10 托管 Debian 13 x86_64 / JDK 21 / Spring Framework 6.1.21 / Tomcat 10.1.62 / POI 6.0.0 / Connector/J 8.4.0 / MySQL 8.0.46 InnoDB TLS。使用嵌入式 Servlet，不是实际 Spring Boot 控制器、前端、平台或供应商集成；未验证多文件写入、限额耗尽、并发压测或鉴权。参考 [Spring multipart 解析器](https://docs.spring.io/spring-framework/docs/6.1.21/javadoc-api/org/springframework/web/multipart/support/StandardServletMultipartResolver.html)、[Spring 6.1.21 文件接口实现](https://github.com/spring-projects/spring-framework/blob/v6.1.21/spring-web/src/main/java/org/springframework/web/multipart/support/AbstractMultipartHttpServletRequest.java#L80-L99)、[HTTP 联调源码](UploadHttp.java)。

<a id="lost-upload-receipt"></a>

## 上传断线后，查回这一次导入的原结果

**解决什么问题？** 发货表已落库，页面却没收到回复。仅靠行唯一键，重传会把「本次新登记 2 条」变成「新登记 0 条、已有 2 条」，人不知道第一次是否成功；如果重传的文件已经被改过，不能把它误当成原操作。

**怎么使用？** 为用户的一次上传分配稳定的请求号，页面超时后保留原请求号，有[只读查询](#query-original-receipt)先查询；需要安全重传时才用原文件。服务端用「已认证供应商 + 请求号」锁定导入回执。把原始结果与对应业务行一次提交。新的上传操作有新的请求号，但发货行唯一键仍然限制重复落库。

1. **解析**：文件通过既有 [POI 文本校验](ImportMysql.java)后，拒绝文件内重复的「订单号 + 发货行号」。按这两个字段排序，对所有有业务含义的字段（订单号、发货行号、运单号）及格式版本生成摘要。示例字段限 ASCII，不允许作为分隔符的 NUL；真实模板若增加仓库、数量或其他写入字段，也必须纳入摘要。同一组行换顺序仍认作重试；`000042` 和 `42` 仍是不同运单。若业务要求原始文件字节完全相同，则改用原始文件摘要，重新保存 XLSX 也会被拒绝。
2. **登记**：在同一个短 InnoDB 事务内占用 `(supplier,request_key)`，写发货行、记录首次返回的新登记与已有条数，再提交。已有回执就比较摘要，同内容返首次结果；同号却是不同内容返回 409，不写业务行。行冲突（同一发货行的运单变了）整批连回执一起回滚，更改现有运单需另走流程。
3. **断线或重试**：提交后才回 HTTP 成功；没有回包时，不推断数据库没提交。用原请求号与原内容重试可拿回原回执，也不会盖掉其他运单。保留回执至少覆盖客户允许重试的时间窗口；若回执已删，只能保住行去重，不能重建当时的首次结果。遇到暂时性库错误按原请求号重试整个事务，不自动换号或覆盖冲突。大型文件可另做分批任务和持久进度；没有验证该组合。

```sh
sh labs/poi-shipment-literal-id/verify.sh --receipt
```

[事务、HTTP 断线注入与状态断言](ImportReceipt.java) · [原导入器](ImportMysql.java) · [Spring multipart 入口对照（独立例程）](#multipart-single-workbook)。

| 场景 | 实测结果 |
| --- | --- |
| 回环 HTTP 已提交后还没回响应便断开 | 客户端收到 I/O 错误；数据库有 1 个回执、2 条发货。保持原号，交换 XLSX 的两行重新上传，同样返回「新登记 2、已有 0」。 |
| 原号换内容、文件里的重复行 | 原号换内容 409；一份表重复同一发货行 422，库无新行。 |
| 新号中先合法插入一行，随后旧运单冲突 | 409；前面的新行和这次回执一并回滚。修正后可登记新行 1、已有 1。 |
| 同表以新号上传、另一供应商用相同号 | 新号回执为 0/2，不复制发货行；2026-12-11 的独立供应商用相同文件另得 2/0，下面的独立权限样本改用一行。 |

2026-12-11 23:00 北京时间，在 OpenAI 托管 Debian 13 x86_64、JDK 21、POI 6.0.0、Connector/J 8.4.0、真实 MySQL 8.0.46 上实测。以 JDK 回环 HTTP 故意在提交后断开，传真实 XLSX 请求体，不是 Spring multipart 或代理超时联调。样例固定合成供应商，未验证实际身份鉴权、并发上传、断库 COMMIT 回包、归档、外部发货或大文件。运行器在独立临时目录安装依赖，不写共享 Maven 缓存。

参考 [Apache POI XSSF 说明](https://poi.apache.org/components/spreadsheet/quick-guide.html)、[MySQL InnoDB 锁定读取](https://dev.mysql.com/doc/refman/8.0/en/innodb-locking-reads.html)、[JDK 21 HttpExchange](https://docs.oracle.com/en/java/javase/21/docs/api/jdk.httpserver/com/sun/net/httpserver/HttpExchange.html)。

<a id="query-original-receipt"></a>

### 重新打开页面，找不到刚上传的文件，能只查原结果吗？

**可以。页面在上传前记住原请求号，刷新后用已登录身份查询该号的已提交回执。** 不用找回 Excel，不用为这次查询留存整本文件。收到 `registered` 只表示本地发货行已登记，并不是已叫件、已交运或已通知平台。

| 接入点 | 最小做法 |
| --- | --- |
| 前端 | 在首次 POST 前保存请求号，按当前账户/供应商分开保存；重新进页只发 `GET /receipt/{requestKey}`，不传文件或选择供应商。收到 404 显示“暂未查到已提交回执”，保留原号，按产品策略再查或人工核对；不要自动用新号提交。 |
| 后端 | 从认证上下文取供应商；请求号是定位键，不是权限。额外传供应商不改变查询范围。新开主库只读查询，只按 `(supplier, request_key)` 读取已填好的回执计数，不用锁定读，不解析文件、不创建回执。所有结果设置 `Cache-Control: no-store`，不要让缓存记住短暂的 404 或在不同登录间复用结果。 |
| 返回与恢复 | 200 读出当时的条数；不存在、未提交、已回滚或别的供应商有此号时，返回同样的 404 文本。身份缺失 401；数据库故障用独立失败状态而非假 404。若需确实重传，本页 POST 仍要求原号 + 同内容；若只查状态则无需原文件。 |

同一个旧例程入口 `sh labs/poi-shipment-literal-id/verify.sh --receipt` 会运行上述 POST 回归及真实 GET：

- POST 完成两条发货行和回执写入后在提交前停住。另一个 HTTP 请求对同一供应商读主库：404，独立数据库连接仍看到 0 行、0 回执，不等写事务先提交。
- 放开提交后，服务器有意断掉回复，客户端收到 I/O 错误。移除这次实际上传所用的临时工作簿，以**新 HTTP 客户端仅凭原请求号**获取 200 与原始“新登记 2、已有 0”。这段查询没有发下一次 POST，库仍是 2 条发货登记、1 个回执。
- 供应商 B 在自己尚无该号时查到与未知号相同的 404，附带供应商参数也不能改查询范围；B 用同号独立提交一条后，B 查到 1/0，A 仍是 2/0。无登录为 401。冲突导致 POST 回滚的新号，查回执仍为 404；不覆盖现有运单。

**2026-12-12 08:00 北京时间**：托管 Debian 13 x86_64 / JDK 21.0.13.1 / POI 6.0.0 / Connector/J 8.4.0 / MySQL 8.0.46 InnoDB TLS。回环 GET/POST、真实 XLSX 与单主库；双身份由测试服务器的合成认证上下文提供，不相当于线上鉴权。未测前端页面或本地存储、防枚举时延、只读副本、查询停库、跨库事务、并发上传压测、真实聚米或任何外部发货。查不到只表示本次没有看到已提交回执；不承诺过了保留期限仍可找回。

参考 [MySQL 一致性非锁定读](https://dev.mysql.com/doc/refman/8.0/en/innodb-consistent-read.html)与 [HTTP GET](https://www.rfc-editor.org/rfc/rfc9110.html#name-get)。

<a id="concurrent-upload-receipt"></a>

## 发货 Excel 同号并发上传：谁的回执生效？

**解决什么问题？** 页面重复点击或者用户在原上传还没返回时重试，两份真实 XLSX 同时到达。只对业务行做唯一约束，第二个请求可能返回「新登记 0」，误让页面以为第一份没登记；用同号误换内容也不应覆盖先提交的运单。

**怎么用？** 小批量且发货行、回执同库时，先用 POI 校验并整理业务行，再开启事务。用 `(supplier, request_key)` 的主键争回执，以整理后的**业务行摘要**区分同内容和换表；原始 XLSX 即使排序不同，业务字段相同仍可以重放。抢到主键才写业务行，回执和业务行同一事务提交。冲突后从已提交回执比较摘要：相同拿首次条数，内容不同返回 409。客户端已有原号时先查询；真要重试则使用原号原内容。真实锁超时或死锁属于可重试的暂时错误，须回滚整个事务，不能当成换表冲突或改号重试。本例不测试这些错误码。

```sh
sh labs/poi-shipment-literal-id/verify.sh --receipt
```

[运行源码](ImportReceipt.java)在 HTTP 层同时发两个 POST，用另一个真实 MySQL 连接的 `performance_schema.data_lock_waits` 观察回执主键行锁，再放过首个事务。此处是**谁先完整提交谁绑定**，不是谁先点上传就占了号；如果产品必须把号永远绑定第一次看到的文件（即使事务失败），应另设计先登记的持久会话和恢复流程，不能沿用此语义。

| 并发场景 | 实际结果 |
| --- | --- |
| 首次未提交，另一个相同业务行、不同 XLSX 字节的请求在等 | 回执 GET 暂为 404，库无可见行；首次提交后两次响应都是「新登记 2、已有 0」，只有 1 个回执和 2 条业务行。 |
| 首次提交，第二个同号传不同运单和明细 | 第二个返回 409，仍是第一次的 2 条，没写入新的发货行。 |
| 首次暂存了原文件两行和回执，但提交前回滚 | 等待中的另一个有效文件取得该号并返回 2/0；库只保留后者的行，第一份未提交的内容未绑定该号。 |

2026-12-13 北京时间实测：托管 Debian 13 x86_64、OpenJDK 21.0.13.1、Apache POI 6.0.0、Connector/J 8.4.0、MySQL 8.0.46（回环 TLS），同一真实 JDK HTTP 服务器和单主库、合成供应商。验证两请求竞态和已提交回执，不是并发压测；不含正式账号、实际聚米或承运商、Spring multipart 竞态、跨库、分批大文件或运单提交。参考 [POI XSSF 示例](https://poi.apache.org/components/spreadsheet/quick-guide.html) · [MySQL InnoDB 语句与锁](https://dev.mysql.com/doc/refman/8.0/en/innodb-locks-set.html)。
