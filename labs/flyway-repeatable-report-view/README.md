# Flyway + H2 通过可重复迁移更新发货报表视图

## 在项目中解决什么问题

仓库报表原来按全部订单统计件数，下一次发布只统计已发货订单。报表仍读取同一个视图和列名。Flyway 在版本化脚本中管理表结构和种子数据，在可重复脚本中管理视图定义。数据库重新应用这条视图定义后，报表使用新口径，原订单仍保存在源表。[Flyway 可重复迁移](https://documentation.red-gate.com/flyway/flyway-concepts/migrations/repeatable-migrations)

## 怎么使用

1. 把创建表和初始化数据分别放入 `V1__create_shipment_table.sql`、`V2__seed_shipment_orders.sql`。已经执行的版本化脚本由历史表记录版本和 checksum，后续结构变更应增加版本脚本。[建表](src/test/resources/report-view/V1__create_shipment_table.sql) · [种子数据](src/test/resources/report-view/V2__seed_shipment_orders.sql) · [版本化迁移](https://documentation.red-gate.com/flyway/flyway-concepts/migrations/versioned-migrations)
2. 用 `R__shipment_report.sql` 管理视图。SQL 使用 `CREATE OR REPLACE VIEW`，可在数据库里再次执行。变更报表时更新这一份 `R__` 文件，保留视图原有输出列 `warehouse` 和 `reported_units`。[原视图](src/test/resources/report-view/R__shipment_report.sql) · [改后的视图](src/test/resources/report-view/shipment_report_dispatched_only.sql)
3. Java 发布步骤使用 `org.flywaydb:flyway-core:13.13.0` 和目标数据库驱动，配置迁移路径与数据源后执行 `migrate()`。首次运行先应用待执行的版本化脚本，再应用可重复脚本。以后同名 `R__` 的 checksum 变化时，Flyway 会重新执行它，并在 `info()` 显示旧批次和当前状态。[Java API](https://documentation.red-gate.com/flyway/reference/usage/api-java) · [历史记录与状态](https://documentation.red-gate.com/flyway/flyway-concepts/migrations/flyway-schema-history-table)

## 怎么运行和验证

需要 JDK 17 和可下载 Maven 依赖的网络，从仓库根目录执行。

```sh
./mvnw -B -ntp -f labs/flyway-repeatable-report-view/pom.xml clean test
```

JUnit 把 SQL 复制到临时迁移目录，在同一个 H2 文件库执行四次 `migrate()`。第三次运行前只替换临时目录里的 `R__shipment_report.sql`，向视图加上 `WHERE status = 'DISPATCHED'`。每轮通过独立 JDBC 连接复读视图和迁移历史。[集成测试](src/test/java/io/github/middlewarelab/flyway/RepeatableReportViewTest.java) · [Flyway 的 H2 驱动说明](https://documentation.red-gate.com/flyway/reference/database-driver-reference/h2)

| 运行 | 本轮执行脚本数 | 报表结果 |
| --- | ---: | --- |
| 首次迁移 | 3 | east `7`，west `16`。 |
| 原样重跑 | 0 | east `7`，west `16`。 |
| 只改 `R__` 后运行 | 1 | east `4`，west `6`。 |
| 改完后再次原样运行 | 0 | 保留最新视图。 |

测试核对 `V1`、`V2` 的原历史记录和源表四条订单内容，并检查 `R__` 新旧 checksum 不同。通过 `info()` 查看旧视图迁移状态 `Superseded`，新视图状态 `Success`。[Flyway 迁移状态](https://documentation.red-gate.com/flyway/flyway-concepts/migrations/flyway-schema-history-table)

2026-12-03 在 macOS 26.5 ARM64、JDK 17.0.16、Flyway 13.13.0 和 H2 2.5.252 上实测。执行脚本数依次是 `3 → 0 → 1 → 0`，视图脚本的 checksum 从 `241186614` 变为 `-369309460`。[Flyway 13.13.0](https://github.com/flyway/flyway/releases/tag/flyway-13.13.0)
