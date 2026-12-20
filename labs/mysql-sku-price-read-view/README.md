# MySQL 商品价格确认：锁到新版本，不代表普通 SELECT 也读到新价

**解决什么问题？** 下单事务先普通读到 SKU 版本 1、¥12。运营在另一事务把版本和金额一起提交为版本 2、¥15。下单事务随后锁读版本得到 2，再普通查价格却仍是 ¥12。即使写入端已原子发布，读入端也会拼出从未存在过的「版本 2、¥12」。

**怎么使用？** 在 MySQL 8.0 / InnoDB 的短事务中，确认价格时先锁版本根行，再对所有要参与决定的价格行使用锁定读，复核用户确认的版本**和**金额。发布端也先锁或更新同一根行，再一次提交明细与版本。过期或金额不符就回滚，重新报价，不自动按新价下单。

1. 应用用 [DDL](schema.sql) 所示的 SKU 稳定主键定位根行与价格。这个例子价格行是原地改价。若实际保存不可变版本，可以用版本键读取明细，但也要明确快照能否看到该版；不要把缺行解释为零。
2. 定价发布和确认都按根行 → 价格行的顺序。确认用 [代码](check.py) 中的 `FOR SHARE`，从同一个主库事务连接回读；需要修改被锁行时应设计对应的排他锁和顺序。不要用普通快照读作为锁定确认的金额来源。
3. 纯列表浏览若仅需同一个历史视图，可全用同一只读快照。锁定确认与报表是两种用途，不能互换。生产系统还需处理锁等待、死锁、金额范围、真实结算条件和幂等。
4. 此处确认只保存报价回执，不扣库存也不部署。回执必须等数据库提交成功后再答复。

Linux x86_64 非 root，Python 3/pip、curl、dpkg-deb、sha256sum；在仓库根目录：

```bash
sh labs/mysql-sku-price-read-view/verify.sh
PYTHONOPTIMIZE=1 sh labs/mysql-sku-price-read-view/verify.sh
```

2026-12-20 用 MySQL 8.0.46 / InnoDB（显式 REPEATABLE READ）和 PyMySQL 1.1.2 两条 TCP 回环连接测试。旧事务先建立快照，再让另一连接发布新价。混合读取真实得到 2/1200；旧版 1/1200 和错配 2/1200 均未写确认。版本 2/1500 确认后另一连接只查到一条正确回执。未测试锁超时、多 SKU、在线连接池、扣库或生产结算。

依据：[MySQL 隔离级别与快照](https://dev.mysql.com/doc/refman/8.0/en/innodb-transaction-isolation-levels.html) · [锁定读](https://dev.mysql.com/doc/refman/8.0/en/innodb-locking-reads.html) · [InnoDB 行读取源码](https://github.com/mysql/mysql-server/blob/8.0/storage/innobase/row/row0sel.cc)。
