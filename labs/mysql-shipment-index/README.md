# MySQL 复合索引优化发货流水查询

## 在项目中解决什么问题

门店对账按门店和日期查发货流水。若每次先扫整张表再筛选，数据增长后，查一天也要读大量无关记录。MySQL InnoDB 的二级索引可以按门店定位，再扫描这家店的时间范围。使用 `EXPLAIN ANALYZE` 执行同一条查询，核对优化前后的访问方式、实际行数和返回结果。[复合索引](https://dev.mysql.com/doc/refman/8.4/en/multiple-column-indexes.html) · [执行计划](https://dev.mysql.com/doc/refman/8.4/en/explain.html#explain-analyze)

## 怎么使用

1. 在测试库运行 [setup.sql](setup.sql)，生成 50 家门店的 20,000 条模拟记录，表上只有主键。用 [query.sql](query.sql) 查门店 8 的一天流水，保存排序后的结果。时间条件用左闭右开区间，`id` 让相同时间的记录也有固定顺序。
2. 在该 SELECT 前加 `EXPLAIN ANALYZE FORMAT=TREE`，查看最下方访问节点。先按门店等值过滤，再按时间范围过滤，因此在门店列和时间列上建立下面的索引。[范围查找](https://dev.mysql.com/doc/refman/8.4/en/range-optimization.html)

   ```sql
   CREATE INDEX ix_shop_shipped ON shipment_history (shop_id, shipped_at);
   ANALYZE TABLE shipment_history;
   ```

3. 原样重跑查询与执行计划。在访问节点上查看 `actual time=... rows=... loops=...` 中的实际行数。`cost=... rows=...` 是优化器估算，父节点的行数可能已经经过过滤。本例两种访问方式都只执行一轮，直接对照访问节点的行数即可。[执行计划字段](https://dev.mysql.com/doc/refman/8.4/en/explain.html#explain-analyze)

业务项目若用 MyBatis，Mapper 仍执行同一个带门店和时间参数的 SELECT。把索引 DDL 放入项目的数据库迁移脚本，在与生产分布接近的数据上核对扫描行数和结果。在本例中，MySQL 自行选择索引来定位记录，运费仍从表记录读取。[Flyway 迁移示例](../flyway/README.md)

## 怎么运行和验证

需要 Python 3、Docker 以及能拉取镜像的网络。在仓库根目录运行。脚本使用锁定镜像摘要的 MySQL 8.4.13，容器无外部网络和端口映射，执行结束后移除临时容器及其匿名数据卷。[MySQL 官方镜像](https://hub.docker.com/_/mysql) · [官方打包仓库](https://github.com/docker-library/mysql)

```sh
python3 labs/mysql-shipment-index/verify.py
```

| 阶段 | 访问节点 | 实际行数 | 返回结果 |
| --- | --- | ---: | --- |
| 创建索引前 | `Table scan` | 20,000 | 29 条 |
| 创建索引后 | `Index range scan` 使用 `ix_shop_shipped` | 29 | 与之前逐行一致 |

`EXPLAIN ANALYZE` 会实际执行语句。时间统计受机器、缓存和并发影响，本实验以访问节点与行数为断言。生产索引的收益也取决于查询条件和数据分布。

2026-12-03 在 macOS 26.5 ARM64、Docker Engine 27.3.1、Python 3.13.7 和 MySQL 8.4.13 上实测通过。全表扫描节点的估算是 19,982 行，实际为 20,000 行。新增索引后，范围扫描节点实际返回 29 行，查询前后的记录及顺序均一致。
