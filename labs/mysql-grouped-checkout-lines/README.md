# MySQL 同 SKU 多条订单行：扣库按合计，履约仍按原行

## 这个组件在项目中解决什么问题

结算里 SKU A 有两行：普通价买 2 件，另一价格买 1 件；SKU B 买 1 件。A 原有 5 件、B 原有 3 件，正确扣减后都是 2 件。直接把库存表 `UPDATE ... JOIN` 每张订单的原始明细，MySQL 对同一目标库存行只更新一次，即使匹配两条明细；不是将两行的数量自然累加。消费者收到断线重试时也不能再扣一次。

## 怎么使用

1. 需要 MySQL 8.0、InnoDB。订单保存各自稳定的行号、SKU、数量、成交单价；正式扣库前按已确认的订单版本冻结这些输入。实际系统有租户、仓库或多维库存时，分组和锁定用完整库存键，不能简单按 SKU 跨仓合并。
2. 在库存与订单同库的事务中，先按订单键锁订单，识别已完成重试。按库存键固定排序取得一键一行的总量；用条件更新逐键扣库存，要求扣减成功一行。任何 SKU 不存在、不可售或库存不足，回滚整个事务，不能只撤掉当前行。正整数数量确保一行匹配时确实发生扣减。
3. 同事务保存预留状态或成功回执，提交后才答复成功。**只在扣库视图合并**，原订单明细保留给对价、拆包、物流和售后。实现级别的原请求指纹、提交断线、死锁/1205 重试和有界次数见[主结算示例](../mysql-checkout-reservation/README.md)。

```sql
SELECT sku, SUM(qty) AS required FROM checkout_line
WHERE order_id = ? GROUP BY sku ORDER BY sku;

UPDATE stock SET available = available - ?
WHERE sku = ? AND active = 1 AND available >= ?;
```

## 怎么核对结果

非 root Linux x86_64；准备 Python 3、pip、curl、dpkg-deb 和下载网络。

```sh
sh labs/mysql-grouped-checkout-lines/verify.sh
```

Debian 13 x86_64、MySQL 8.0.46、Python 3.12.16 / PyMySQL 1.1.2。直接 JOIN 的反例只要求观察 A 漏扣，不依赖它选了哪条来源行。排序合计后 A=2/B=2，重发同一订单不再扣；另一单在 A 可扣但 B 不足时整单回滚；后一个 SKU 不存在时一样回滚。独立读取确认另外两张订单仍 NEW，A 的两个单价和行号都保留。

这是一次性回环数据库的小样本，不验证跨库存服务、拆仓策略、争锁压测或生产订单。

[MySQL UPDATE 语义](https://dev.mysql.com/doc/refman/8.0/en/update.html) · [MySQL 上游 UPDATE 测试](https://github.com/mysql/mysql-server/blob/mysql-8.0.46/mysql-test/t/update.test)
