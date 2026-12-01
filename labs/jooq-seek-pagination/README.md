# jOOQ + H2 订单列表游标分页

## 在项目中解决什么问题

运营后台按创建时间从新到旧浏览订单。读取第一页后，如果另一笔新订单插到最前面，下一次按行数偏移查询会把第一页末尾那笔订单再读一遍。用 jOOQ 的 `seek()` 保存上一页末行的排序值，下一页从该边界继续。H2 通过 JDBC 执行实际 SQL。

## 怎么使用

1. 准备 JDK 21，加入开源版 `org.jooq:jooq:3.21.10`。通过 `DSL.using(connection, SQLDialect.H2)` 声明驱动连接和 SQL 方言。实验用 H2 2.5.252 内存数据库。[Maven 依赖](pom.xml) · [JDK 版本矩阵](https://www.jooq.org/download/support-matrix-jdk)
2. 固定排序 `created_at DESC, id DESC`。创建时间和主键均非空，时间相同的订单再按唯一 ID 排序。实验表为该顺序创建了联合索引。[建表 SQL](src/test/resources/schema.sql)
3. 第一页从排序顶部取固定条数。把该页最后一行的 `created_at` 和 `id` 一起带到下一次请求。沿用相同排序和过滤条件，调用 `seek(createdAt, id).limit(pageSize)`。[Java 查询](src/main/java/io/github/middlewarelab/jooq/OrderHistory.java) · [jOOQ SEEK](https://www.jooq.org/doc/3.21/manual/sql-building/sql-statements/select-statement/seek-clause/)

下一页等价于查询小于游标二元组的记录。时间与上一页末行相同的订单仍按 ID 判断。

```sql
SELECT "id", "created_at"
FROM "purchase_orders"
WHERE ("created_at", "id") < (?, ?)
ORDER BY "created_at" DESC, "id" DESC
FETCH FIRST 2 ROWS ONLY;
```

游标用于按稳定排序向后读。这个实验检查排序键不变、页间新增更靠前的行；读取时仍会看到数据库当时可见的数据。

## 怎么运行和验证

从仓库根目录运行。[集成测试](src/test/java/io/github/middlewarelab/jooq/OrderHistoryTest.java) 从一条 JDBC 连接查第一页，再从另一条连接写入并提交新订单。

```sh
./mvnw -B -ntp -f labs/jooq-seek-pagination/pom.xml clean verify
```

| 操作 | 订单 ID |
| --- | --- |
| 插入前读取第一页 | `[105, 104]` |
| 插入排在最前面的订单 106 | 新读取的第一页包含 `106` |
| 偏移 2 行读取第二页 | `[104, 103]`，重复读到 `104` |
| 以订单 104 的时间和 ID 读取游标第二页 | `[103, 102]`，保留同一时间的订单 `103` |
| 按游标继续读取第三页 | `[101]` |

2026-12-01 在 macOS 26.5 ARM64、Corretto 21.0.5 和 OpenJDK 25 上实测，两项测试均通过。另用每页一条记录对照相同创建时间，依次读到订单 `3 → 2 → 1`。

## 官方资料

- [jOOQ 3.21.10 源码](https://github.com/jOOQ/jOOQ/tree/version-3.21.10) · [jOOQ 入门教程](https://www.jooq.org/doc/3.21/manual/getting-started/tutorials/jooq-in-7-steps/)
- [H2 数据类型](https://h2database.github.io/html/datatypes.html)
