# MySQL + Apache POI：按明细游标完整导出发货 XLSX

**解决什么业务问题？** 主表一页只有几张发货单，却有一张带 25,000 条明细。即使 Excel 只在内存保留最近的行，一次把该单所有明细放进 Java `List`，这个列表仍然很大。只加一次 `LIMIT` 又会漏行。

**怎么使用？** 在异步导出 Worker 内先按已授权的账户、仓区和筛选条件取主单。对每个主单按不可变的明细 ID 续查，每批至多 1,024 条，写完本批再取下一批。Apache POI 另用 SXSSF 保留 32 行写入窗口；文件全部写完、工作簿关闭后才交付。两处上限相互独立。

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

**怎样选方案？** 小单且有可靠业务上限时，父单页后一次批查最省往返。明细数量可能高度倾斜时用明细游标。若导出合同就是一行一条明细且不需要空父单行，可以在授权条件下直接从明细分页，减少逐单查询；本例未验证该替代方案。慢作业如果必须对账，不宜长时间占着 MySQL 事务，优先评估按不可变发布版本导出。短作业要求途中新增不混进同一份文件时，可像本例把主单与各批放在**同一个** MySQL `REPEATABLE READ` 只读事务里做普通查询；分开按批开启新事务不是同一个快照。用作业截止时间限制事务时长，失败后重跑整个导出；需要跨次复用同一版本时使用可重读的冻结版本，不沿用临时快照的游标。

## 运行与核对

Linux x86_64 非 root、JDK 21、Python 3、curl 和 dpkg-deb。在仓库根目录：

```sh
sh labs/mysql-poi-shipment-detail-export/verify.sh
```

脚本使用独立临时目录、校验固定 JAR、初始化回环 MySQL 测试实例，运行后移除下载、数据库及 Excel。默认从官方分发点获取 MySQL、Connector/J 与 POI，不需要 Docker 或 Maven。想复用已经校验的隔离夹具，可用 `LAB_MYSQL_ROOT`、`LAB_LIBAIO_DIR`、`LAB_PYMYSQL_DIR` 和 `LAB_EXPORT_JARS` 指向现有目录，不清理调用者资源。

2026-12-15，云端 Debian Linux x86_64、OpenJDK 21.0.13.1、MySQL 8.0.46/InnoDB、Connector/J 8.4.0、POI 6.0.0。三张同账户主单（25,000 条、0 条、3 条）和另一账户的干扰数据：

| 对照 | 单次返回给 Java 的最大明细列表 | XLSX 读回 |
| --- | ---: | --- |
| 一次读该单全部 | 25,000 | 25,003 条实明细 + 1 条空父单 |
| 每单只取一次 LIMIT | 1,024 | 1,027 条实明细 + 1 条空父单，漏 23,976 条 |
| 每单按末尾 ID 续查再写 | 1,024 | 25,003 条实明细 + 1 条空父单，顺序及金额与第一组相同 |

用 XSSF 读回并逐行核对文本 ID、重复 SKU 和整数分；完整结果合计 125,023 分。第一批后另一连接真实提交 999 分的新行，新连接能查到，本份一致性快照不混入。注入第二批前的读取失败后，没有发布文件或遗留暂存件。未测进程强杀、跨文件系统/对象存储、真实身份和渠道、大批并发、JVM 堆峰值或生产容量。XSSF 全量读回仅用于验收，不能用来证明大文件的读取内存上限；SXSSF 行窗口也不限制样式、合并单元格等工作簿整体状态及临时磁盘用量。

官方资料：[MySQL 一致性读](https://dev.mysql.com/doc/refman/8.0/en/innodb-consistent-read.html) · [MySQL LIMIT](https://dev.mysql.com/doc/refman/8.0/en/limit-optimization.html) · [POI SXSSF](https://poi.apache.org/components/spreadsheet/how-to.html#sxssf) · [POI 官方源码](https://github.com/apache/poi)。
