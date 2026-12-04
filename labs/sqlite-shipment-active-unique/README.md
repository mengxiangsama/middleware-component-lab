# SQLite 部分唯一索引：一个订单只保留一张当前运单

## 这个组件在项目中解决什么问题

仓库客服取消旧运单后可以为同一个订单重新打单，但客服和自动出库任务如果同时点了重打，不能各生成一张有效单。普通的订单号唯一索引会让历史运单阻止重打；只在应用里先查询再插入又挡不住并发。用 `WHERE cancelled_at IS NULL` 限定唯一约束：同一商家的同一订单最多一张有效单，取消的历史保留。

## 怎么使用

1. 用[建表脚本](schema.sql)创建部分唯一索引，列为 `(merchant_id, order_id)`，约束仅涵盖未取消的行。导入到既有库前先查重并按业务处理，不要直接删除历史。
2. 在出库服务以[写入语句](create_active.sql)创建有效运单。其冲突目标也要带同一谓词。通过 `RETURNING` 区分本次创建和已有有效单；没有返回行时查看当前状态，不重复触发打印。未指定约束的错误不当作幂等成功。
3. 取消请求应带当时的具体运单 ID，并限制商家和在用状态。迟到的旧取消不能把同订单刚重建的新运单作废。外部打印是否成功需要另外保存和处理，本例不会用数据库创建结果冒充打印完成。

从仓库根目录运行，需 Python 3 和支持 `RETURNING` 的 SQLite（3.35.0 或更新）：

```sh
python3 -B labs/sqlite-shipment-active-unique/verify.py
```

| 核对点 | 实测 |
| --- | --- |
| 两个连接尝试创建同一商家的同一订单运单 | 恰有一次返回新 ID，数据库只一条有效行 |
| 取消 101 再创建 102，随后重放取消 101 | 保留历史 101，102 仍有效 |
| 不同商家拥有相同订单号 | 各有自己的有效单 |
| 冲突目标漏掉部分索引谓词 | 语句被拒，数据库不新增行 |

Debian 13 x86_64、CPython 3.12.16、SQLite 3.53.1，本机 WAL 文件使用真实独立连接。没有联调承运商、打印机、其他数据库或生产负载。如果使用 MySQL/PostgreSQL，不要直接套 SQLite 的测试结论和语法。

参考：[SQLite 部分索引](https://www.sqlite.org/partialindex.html) · [SQLite UPSERT](https://www.sqlite.org/lang_upsert.html) · [上游 UPSERT 测试](https://github.com/sqlite/sqlite/blob/master/test/upsert1.test)
