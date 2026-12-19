# MySQL JSON_ARRAYAGG：一张发货单一行，明细完整、有序、空单是 []

## 这个组件在项目中解决什么问题

仓库列表一页两张单。101 有三条明细，前两条同 SKU、同运单和金额，但原行不同，都必须保留。102 只有一条作废记录，应该返回空数组。直接对主单的 LEFT JOIN 结果聚合可能给空单一个 `[null]`；添加窗口排序但仍用默认窗口，选第一条时又只拿到第一条明细。

## 怎么使用

1. MySQL 8.0/InnoDB。先按授权的租户和稳定主单号选择一页，再按租户＋主单补明细。表内用每张单唯一的原始行号，不能用 SKU 去重，也不依赖插入次序。运单号从文本列读取，保留前导零、十九位数字。
2. 小明细用 [page.sql](page.sql)：对**实际有效明细**按租户与主单分区、按行号排序，并显式使用 `ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING`。与窗口内同分区的行号配合仅取一行。普通不带窗口的 `JSON_ARRAYAGG` 不承诺元素顺序；外层 `ORDER BY` 只排发货单。
3. 用主单左连接已有的聚合行，缺明细时用 `JSON_ARRAY()`。不要对补出来的 NULL 行直接聚合。绑定参数依次为可信租户、上一页主单 ID、每页主单数；Java/MyBatis 接入时按数据库驱动实际返回值映射 JSON，若不希望 SQL 为整个分区生成数组，改用一次按原行排序的明细批查，再在 Java 组装。
4. 只用于明细有明确上限的小单，先限制单页大小和响应体。对大单用[明细续查](../../docs/scenarios/shipment-header-pagination.md#xlsx-detail-keyset)，不要在聚合前用 LIMIT 静默裁剪明细。跨页发生写入并不拥有固定快照。

Linux x86_64 非 root，Python 3 / pip、curl、dpkg-deb。从仓库根运行；脚本使用仓库现有隔离实例工具和固定包版本，不连接线上库：

```sh
sh labs/mysql-shipment-json-details/verify.sh
PYTHONOPTIMIZE=1 sh labs/mysql-shipment-json-details/verify.sh
```

**2026-12-20 实测**：Debian 13 x86_64、CPython 3.12.16、MySQL 8.0.46、PyMySQL 1.1.2。两种模式均通过。101 为 `[10,20,30]` 合计 1000 分，两个 SKU-X 均保留，`000042` 和十九位号仍是字符串。102 为 `[]`，下一页才读到 103；另一租户的同号单隔离。错误对照：默认帧第一行为 `[10]`，在空单的 LEFT JOIN 上直接聚合得到 `[null]`。仅验证同 SQL 内的合成分页与 JSON，未验证 JDBC/MyBatis、跨页一致性或大表性能。

参考：[MySQL 聚合函数](https://dev.mysql.com/doc/refman/8.0/en/aggregate-functions.html#function_json-arrayagg) · [MySQL 窗口帧](https://dev.mysql.com/doc/refman/8.0/en/window-functions-frames.html) · [8.0.46 官方窗口 JSON 示例测试](https://github.com/mysql/mysql-server/blob/mysql-8.0.46/mysql-test/t/window_jsonaggs.test)。
