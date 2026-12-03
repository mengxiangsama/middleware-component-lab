# jOOQ MULTISET + H2 查询发货单与货品明细

发货列表的每一项要同时返回仓库和该发货单的货品明细。jOOQ 用 `MULTISET` 把明细子查询作为一个嵌套列，查询结果每张发货单只占一行。Java 将这一列映射为 `List<Line>`，便于直接组装接口响应。

## 怎样接入

1. 引入开源版 `org.jooq:jooq:3.21.10`，把项目的 JDBC 连接和实际数据库方言配置到 `DSLContext`。实验使用 H2 2.5.252 内存数据库。
2. 在 [查询](src/main/java/io/github/middlewarelab/jooq/ShipmentMultiset.java) 的外层选择发货单 ID 和仓库。在 `multiset(select(...))` 内，用 `l.shipment_id = s.id` 关联当前发货单，并按明细的 `sort_order`、`id` 排序。
3. 明细子查询通过 `convertFrom` 与 `Records.mapping` 转成 `List<Line>`。外层用 `fetch(mapping(Shipment::new))` 将每一行转成一个发货单，明细为空的发货单仍有一行，明细列表为 `[]`。

这份实验中，jOOQ 为 H2 生成含 `JSON_ARRAYAGG` 的相关子查询，通过 `COALESCE` 处理空集合。子查询排序写进实际聚合语句。接入其他数据库时，用对应方言复核生成的 SQL、子列表顺序和空集合行为。

## 运行验证

使用 JDK 21 在仓库根目录运行。测试通过 JDBC 创建临时 H2 数据库、插入 3 张发货单和 5 条明细。首次运行需要下载 Maven 依赖。

```bash
./mvnw -B -ntp -f labs/jooq-shipment-multiset/pom.xml clean test
```

| 发货单 | 仓库 | 实测明细顺序（SKU × 数量） |
| --- | --- | --- |
| 101 | east | `TAPE × 3`、`TAPE × 3`、`BOX × 2`、`PAD × 1` |
| 102 | west | `LABEL × 1` |
| 103 | east | `[]` |

断言覆盖发货单顺序、明细数量和顺序。两条同 SKU 同数量的明细均保留。初始化完成后，jOOQ 的 `ExecuteListener` 实测只记录 1 次查询执行。

## 官方资料

- [jOOQ 3.21.10 源码](https://github.com/jOOQ/jOOQ/tree/version-3.21.10) · [JDK 版本矩阵](https://www.jooq.org/download/support-matrix-jdk)
- [MULTISET 与各数据库的翻译示例](https://www.jooq.org/doc/3.21/manual/sql-building/column-expressions/multiset-value-constructor/) · [ExecuteListener](https://www.jooq.org/doc/3.21/manual/sql-execution/execute-listeners/)
- [H2 2.5.252](https://github.com/h2database/h2database/releases/tag/version-2.5.252)
