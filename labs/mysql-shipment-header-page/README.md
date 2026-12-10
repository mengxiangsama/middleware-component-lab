# MySQL：先选发货单，再展开运单

解决发货列表少单、拆单、总费用重复。先用 MySQL 8.0 的 CTE 固定符合筛选的发货单与当页 ID，再左连接运单，含总数与费用的同一条查询输出给列表服务。见[方案与替代方式](../../docs/scenarios/shipment-header-pagination.md)。

## 最小运行

在仓库根目录：

```sh
sh labs/mysql-shipment-header-page/verify.sh
```

需要非 root Linux x86_64、Python 3 与 pip、curl、dpkg-deb；脚本沿用锁定的 MySQL Community 8.0.46 服务端包、libaio、PyMySQL 1.1.2，启动只绑定本机临时端口的 MySQL/InnoDB 实例，无需 Docker。运行结束删除临时数据库和下载文件；不碰既有数据库。应用内只需常规 MySQL 驱动，[page.sql](page.sql) 的命名参数是 PyMySQL 写法，迁入 MyBatis 时改用绑定参数（如 `#{size}`），不要拼接输入。

## 接入与对照

1. 按页面约定确定一行是发货单，不是包裹。每张单的费用已存在发货单上；在 `eligible` 中应用所有单据条件和数据权限。若要按运单找发货单，用 `EXISTS`；随后用另一处 LEFT JOIN 读回当页所有运单。
2. `page` 先以 `created_at DESC, id DESC` 限制发货单数；外层须再次明确排序，运单按自身 ID 排。接口按 shipment_id 保序聚合；tracking_id 为 NULL 表示该单运单为空，不是删除该单。
3. `totals` 只对候选发货单计数和汇总。结果每行重复携带总数/费用，接口只读一次。越界或没有命中时 SQL 仍返回一行统计，shipment_id 为 NULL 时只返回空列表，不生成空单。列表使用数据库内一次读；多个分页请求不共享快照。
4. 示例索引为单据 `(created_at DESC, id DESC)`、运单 `(shipment_id, tracking_no)`。业务库可按固定仓区/状态及运单号选择性检查索引和执行计划；频繁统计全量费用时须评估必要性。本次不证明索引性能，也未运行 MyBatis 自动生成 count。

## 2026-12-10 实测

OpenAI 托管 Linux x86_64、CPython 3.12.16、MySQL 8.0.46 / InnoDB、PyMySQL 1.1.2、回环 TCP/TLS，合成 3 张发货单。103 与 102 创建时间相同，各 ¥8；101 ¥4 且没有运单。每页 2 张单。

| 查询 | 核对结果 |
| --- | --- |
| 先连明细再 LIMIT | 第一页只有 103 的 A、B，第二页又有 103 的 C 和 102 的 D；如果按两页结束，101 消失。对连接结果直接 SUM 得 ¥36，SUM(DISTINCT 费用) 又把两张同价单错并成 ¥12。 |
| 发货单先分页 | 第一页 103[A,B,C]、102[D]，第二页 101[]；全筛选范围 3 张、¥20。 |
| 运单号等于 B | 匹配 103 后仍返回 A、B、C；全筛选范围 1 张、¥8。 |
| 越界 / 无匹配 | 两者列表均为空；越界仍是 3 张、¥20，无匹配则 0 张、¥0。 |

未连接线上应用、承运商、真实履约数据；未验跨请求插入/删除、插件改写、权限配置及性能。[MySQL LIMIT](https://dev.mysql.com/doc/refman/8.0/en/limit-optimization.html) · [CTE 派生优化](https://dev.mysql.com/doc/refman/8.0/en/derived-table-optimization.html) · [EXISTS](https://dev.mysql.com/doc/refman/8.0/en/exists-and-not-exists-subqueries.html) · [InnoDB 一致性读](https://dev.mysql.com/doc/refman/8.0/en/innodb-consistent-read.html) · [MySQL 8.0.46 官方源码](https://github.com/mysql/mysql-server/tree/mysql-8.0.46).
