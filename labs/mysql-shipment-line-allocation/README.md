# MySQL：同 SKU 不同价格的商城订单，拆包后按订单行分配

**解决什么业务问题？** 一单同 SKU 有两行：两件各 ¥10，一件 ¥8。包裹 A 分配第一行的一件，B 分配两行各一件。只用 SKU 关联会把一个发货分配匹配到两条订单行，还可能发超原行数量。

**建议怎么使用？** 订单头保留交易和应付/支付事实；订单行保存下单时的 SPU/SKU、价格、数量与不可变行 ID。发货头仍负责包裹/仓储状态，商城分配通过订单行 ID 和记入的数量串起来。已有可靠订单行关联就复用；老的礼品或背包明细没有商城订单行时，新增独立分配别填假 inventory ID。

```text
商城订单 ── 商城订单行 ← 包裹分配（订单行 ID、数量）── 包裹／发货单
```

## 运行与接入

```sh
sh labs/mysql-shipment-line-allocation/verify.sh
```

Linux x86_64 非 root，Python 3、pip、curl、dpkg-deb、sha256sum。复用 [MySQL 依赖脚本](../mysql-commission-settlement/mysql-env.sh)下载校验服务器包并用回环 TLS，安装隔离 PyMySQL。可以用 `LAB_MYSQL_ROOT`、`LAB_LIBAIO_DIR`、`LAB_PYMYSQL_DIR` 指向已验证的独立依赖。

1. [DDL](schema.sql)用复合键表示同租户、同订单的包裹和原始行；数据库外键防止错挂。生产依实际 ID 范围选键；如果发货单包含多订单，按「包裹＋订单」拆各分配范围，不能套用例程的单订单限制。此例只保留最少 SKU 字段，商用订单行还应保留既有交易快照。
2. 发货服务从鉴权拿租户、内部校验订单已允许履约，传包裹与多个 `(line_id, qty)`。在[同库事务](check.py)先锁包裹，按行号顺序条件增加已分配数，再存分配。任何一行不存在或余量不足就回滚全包裹；不能从 SKU/前端传的价格推断。透传租户 ID 不能代替认证。
3. 本例一次包裹只接受一批不可变分配，用同包裹同请求 ID 和原内容重试。请求 ID 同租户唯一，改数量或跨包裹都冲突；重试不会消费下一份。锁等待和死锁应有界重试整个事务，用原 ID；未交运取消使用独立事务和状态门禁，见[取消章节](#cancel-unhanded-parcel)，不能删分配再重放。数据库分配与真实出库、承运商请求分别确认。
4. 按[订单行关联 SQL](parcel-values.sql)核对分配的原价行金额（未计优惠的货品行额），A ¥10，B ¥18；不是收款或运费。只在已确认外部状态时称为「已发货」；没有可靠行号可关联的旧包裹标「未匹配」，不按 SKU 回填。

## 实测

2026-12-12，OpenAI 托管 Debian 13 x86_64、Python 3.12.16、PyMySQL 1.1.2、真实 MySQL 8.0.46 InnoDB／TLS，合成订单：

| 核对 | 结果 |
| --- | --- |
| A 分配完 | 第一行剩 1、第二行剩 1，共 2 件；另一租户和订单不混 |
| B 与 C 争第一行最后一件 | 实际行锁等待，B 完成，C 拒绝；三个分配数量共 3 件，跨行未超 |
| 原请求重放、错行或同 ID 改内容 | 原包裹原分配，重放消耗 0；异租户／异订单第二行使先前增量、分配和请求引用一起回滚；复合外键拒绝直接插错 |
| 金额 | 按行 ID 为 ¥28；限定同订单但只按同 SKU 关联为 6 行、¥54 |

不同包裹可同时竞争同一订单行，热点行需关注等待。未验证真实承运商、旧数据迁移、同包裹多订单、商品改价、真实支付／退款或吞吐。

官方：[MySQL 锁定读](https://dev.mysql.com/doc/refman/8.0/en/innodb-locking-reads.html) · [UPDATE](https://dev.mysql.com/doc/refman/8.0/en/update.html) · [外键](https://dev.mysql.com/doc/refman/8.0/en/create-table-foreign-keys.html)。独立设计参考：[Shopify Fulfillment](https://shopify.dev/docs/api/admin-graphql/latest/objects/Fulfillment)，不表示联调该平台。


<a id="cancel-unhanded-parcel"></a>
## 取消分配与交运抢同一行：先提交的一边生效

**解决什么问题？** 包裹 102 占了两条同 SKU 原行各 1 件，包裹 101 还占另外 1 件。取消 102 时只释放它自己；不能按 SKU 撤销 101，也不能取消已进入交运流程的包裹后再组包。

**建议怎么使用？** 两个服务入口都按授权的租户／订单／包裹 `FOR UPDATE`。取消只在已分配且 `PRE_HANDOFF` 时释放。交运开始需要先在同一行持久化 `HANDOFF_PENDING`，只有首次提交得到 `HANDOFF_STARTED`；它不是已出库或承运商已接受。后续看到等待状态不能再发新号，也不能释放；应保留原操作 ID，按[承运商未知结果](../../docs/scenarios/carrier-create-unknown.md)对账。此例没有发送外部请求。

1. [建表](schema.sql)原分配身份和行在取消后保留。[取消事务](lifecycle.py)按原行 ID 固定顺序锁／更新，确保 `allocated >= qty`，减每条原分配，再将包裹设为终态 `CANCELLED`。任一失败整笔回滚；旧取消、旧分配均不改数量，原分配重放返回取消而非新成功。
2. [包裹金额核对 SQL](parcel-values.sql)排除已经取消的包裹；交运中的数量仍是已分配，不是实际发货、支付或退款金额。重新组包用新包裹和新分配请求，其余量和旧包裹审计各自可查。
3. 上线时，授权、待发请求的唯一标识、化解死锁的整笔有界重试、审计及未知交运对账口径需单独配置。如果取消必须跨 WMS、库存或承运商，不能用一个 MySQL 事务宣称外部撤销。

运行 `sh labs/mysql-shipment-line-allocation/verify.sh`。2026-12-13 托管 Debian 13 x86_64、CPython 3.12.16、PyMySQL 1.1.2、MySQL 8.0.46 InnoDB 回环 TLS。注入释放首行后异常，另连接仍见原状态和 3 件分配。两个实际后台连接分别在取消先行、交运先行时等待同一包裹行，使用 `performance_schema.data_lock_waits` 确认。取消 102 后只剩包裹 101 的 1 件、¥10；原 102 明细保留，旧取消或原分配重放都不再释放。包裹 101 先进入 `HANDOFF_PENDING`，后来的取消不改变余量；给新包裹分配后活跃汇总回到 3 件、¥28。未核对实际承运商、真实 API、进程强停和库存或退款联动。

[MySQL 锁定读](https://dev.mysql.com/doc/refman/8.0/en/innodb-locking-reads.html) · [死锁处理](https://dev.mysql.com/doc/refman/8.0/en/innodb-deadlocks-handling.html)。
