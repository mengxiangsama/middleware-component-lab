# Liquibase + H2 只在显式 demo 上下文写入样例发货单

发货服务的开发环境需要一条预置运单，生产环境只需要部署表结构。Liquibase 可以把建表和样例数据写入独立的 changeset，并用 `contextFilter="@demo"` 要求显式选择 demo 后才运行样例写入。

| 组件 | 在项目中的用法 |
| --- | --- |
| Liquibase | 未带上下文的 changeset 创建发货表。带 `@demo` 的 changeset 读取运行时过滤条件，决定是否插入样例。 |
| H2 与 JDBC | 分别创建内存数据库，查询发货表和 `DATABASECHANGELOG`，检查哪些 changeset 实际执行。 |
| 部署流水线 | 在专用开发或演示环境显式声明 `demo`。每次部署仍用目标数据库及配置核对计划。 |

## 接入步骤

1. 把公共表结构和演示写入按 [changelog](src/test/resources/shipment-changelog.xml) 拆成两项。若带演示筛选，用 `contextFilter="@demo"` 要求运行环境显式给出该上下文。
2. 示例从 Java API 调用 `Liquibase.update`。默认情况传入空的 `Contexts`，部署环境可以传自己的上下文名称。在 Liquibase 5 CLI 可用 `liquibase update --context-filter=demo` 显式启用演示。当启动时未设置过滤条件，`@` 要求仍生效。
3. 查实际业务表及 `DATABASECHANGELOG`。同一库重复启用 demo 时，Liquibase 已登记样例 changeset 的执行，后续 update 不会重复插入。

## 运行与验证

从仓库根目录用 JDK 17 运行。

```sh
./mvnw -B -ntp -f labs/liquibase-demo-context/pom.xml clean test
```

[测试](src/test/java/io/github/middlewarelab/liquibasecontext/ShipmentContextTest.java) 使用 Liquibase 5.0.4 与 H2 2.5.252。

| 运行配置 | 发货表 | 样例行 | 迁移记录数 |
| --- | --- | ---: | ---: |
| 首次，无上下文过滤条件 | 已创建 | 0 | 1 |
| 同一库显式传 `demo`，连续更新两次 | 已创建 | 1 | 2 |
| 新库显式传 `production` | 已创建 | 0 | 1 |

## 官方资料

- [Liquibase 上下文与显式选择](https://docs.liquibase.com/reference-guide/changelog-attributes/what-are-contexts)
- [Liquibase 5.0.4 发布说明](https://github.com/liquibase/liquibase/releases/tag/v5.0.4)
