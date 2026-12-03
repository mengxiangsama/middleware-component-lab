# Hibernate Envers 查询仓库库存的已提交历史

## 在项目中解决什么问题

仓库运营查到某商品当前可用库存为 9 件时，可能还要知道这条库存记录之前是什么值。Hibernate ORM 管理库存实体和事务，Envers 为标记的实体保存随事务提交的修订。运营端可以按 SKU 查询修订列表，再打开某次修订的库存快照。[Hibernate Envers](https://hibernate.org/orm/envers/)

## 怎么接入

1. 给项目加入与 Hibernate ORM 同版本的 `hibernate-envers`，在 [库存实体](src/main/java/io/github/middlewarelab/envers/WarehouseStock.java) 上添加 `@Audited`。默认审计表以 `_AUD` 结尾，修订记录保存在 `REVINFO`。本例用 H2 的临时内存库自动建表，项目部署时可用自己的数据库迁移维护这些表。[Audited 注解](https://docs.hibernate.org/orm/7.4/javadocs/org/hibernate/envers/Audited.html)
2. 在 Hibernate 会话里读取并修改库存实体，由事务提交库存更新。库存表和审计历史采用同一事务边界。直接用 SQL 或批量 DML 修改库存的应用路径需要另行记录审计。
3. 用 `AuditReaderFactory.get(session)` 获取读入口。先用 `getRevisions(WarehouseStock.class, sku)` 找到修订，再用 `find(WarehouseStock.class, sku, revision)` 读取对应快照。[AuditReader](https://docs.hibernate.org/orm/7.4/javadocs/org/hibernate/envers/AuditReader.html)

## 怎么运行和验证

使用 JDK 17，从仓库根目录运行。

```sh
./mvnw -B -ntp -f labs/envers-stock-history/pom.xml clean test
```

[集成测试](src/test/java/io/github/middlewarelab/envers/WarehouseStockHistoryTest.java)在真实 H2 内存库中对同一个 SKU 执行三笔事务。第三笔会把 `UPDATE` 刷新到数据库，然后用同一事务内的原生 SQL 读到 13，再执行回滚。最后打开一个新会话核对当前值和修订。

| 操作 | 核对结果 |
| --- | --- |
| 创建 SKU 并提交 | 第一份修订的可用库存为 5 |
| 修改 SKU 并提交 | 第二份修订的可用库存为 9 |
| 把库存修改成 13，刷新后回滚 | 新会话读到当前库存为 9，修订快照仍只有 5 和 9 |

在 JDK 17.0.16、Hibernate ORM 与 Envers 7.4.17.Final、H2 2.5.252 上实测通过。[Hibernate ORM 7.4](https://hibernate.org/orm/releases/7.4/) · [H2 2.5.252](https://github.com/h2database/h2database/releases/tag/version-2.5.252)
