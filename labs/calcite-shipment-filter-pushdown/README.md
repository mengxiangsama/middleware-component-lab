# Apache Calcite 在扫描端按仓库筛选发货单

## 项目中解决什么问题

报表通过 SQL 查询自定义发货数据源。数据源能直接按仓库定位分组，Calcite 则能处理包裹数比较等其他条件。把数据源能执行的条件落实在扫描阶段，可以减少传给 Calcite 的行数。

## 怎么一起用

1. 引入 `org.apache.calcite:calcite-core:1.42.0`。自定义表实现 `FilterableTable`，声明 `SHIPMENT_ID`、`WAREHOUSE` 和 `PARCELS` 三列。
2. 在 `scan(context, filters)` 识别仓库列和字符串字面量的等值条件。示例按仓库预先分组，一次扫描应用一个能查到分组的仓库条件，取出对应行后从 `filters` 移除该条件。
3. 把其他条件留在 `filters` 中，由 Calcite 对扫描返回的行求值。用 `jdbc:calcite:` 打开本地 JDBC 连接，把表加入根 Schema，执行 SQL。

```sql
SELECT SHIPMENT_ID
FROM SHIPMENTS
WHERE WAREHOUSE = 'east' AND PARCELS > 2
ORDER BY SHIPMENT_ID;
```

实验在 JVM 内构造 5 条运单，验证扫描端减少的行和 JDBC 最终返回的行。

## 运行与验证

在仓库根目录使用 JDK 17 执行。

```bash
./mvnw -B -ntp -f labs/calcite-shipment-filter-pushdown/pom.xml clean test
```

在 macOS ARM64、JDK 17.0.16、Calcite 1.42.0 实测如下。

| SQL 条件 | 自定义表扫描返回 | Calcite JDBC 最终返回 |
| --- | --- | --- |
| `WAREHOUSE = 'east'` | 应用仓库等值条件并移除这一项，返回东仓 3 行 | `SHP-101`、`SHP-102`、`SHP-103` |
| `WAREHOUSE = 'east' AND PARCELS > 2` | 按仓库缩小到东仓 3 行，保留原来的整个 `AND` 项 | `SHP-102`、`SHP-103` |
| `SHIPMENT_ID = 'SHP-201'` | 返回全部 5 行，保留运单号等值条件 | `SHP-201` |

参阅 [Apache Calcite 发行版本](https://calcite.apache.org/downloads/)、[FilterableTable 的 scan 约定](https://calcite.apache.org/javadocAggregate/org/apache/calcite/schema/FilterableTable.html)、[Calcite Adapter 与 JDBC](https://calcite.apache.org/docs/adapter.html) 和 [1.42.0 TableScanNode 源码](https://github.com/apache/calcite/blob/calcite-1.42.0/core/src/main/java/org/apache/calcite/interpreter/TableScanNode.java#L170-L184)。
