# MySQL 8.0：按商品范围计算优惠券门槛

**解决什么问题？** 购物车有 10 元活动商品和 90 元非活动商品。全场满 100 元的券可以用，限定活动商品满 100 元的券不可以；它的合资格金额只有 10 元。

**怎么使用？** 服务端按已登录用户和购物车取勾选的报价行，金额以分为单位。每张候选券用 `EXISTS` 判断订单行是否属于适用 SPU，再把命中的每条行金额加一次。不要用整车金额比较限品券门槛，也不要用 `SUM(DISTINCT 金额)` 去重。

## 最小接入

1. [建表](schema.sql)：`checkout_line` 是后端定价的购物车行；`buyer_coupon` 是用户候选券；`coupon_policy` 描述门槛、固定面额和显式作用域；`coupon_spu` 保存限制的 SPU，联合主键防同一关联重复。
2. 结算预览的 Mapper 运行 [报价 SQL](quote.sql)。把第 1、2、3 个 PyMySQL 参数分别换为绑定的用户、购物车、同一用户（JDBC 用 `?`，MyBatis 用 `#{buyerId}`、`#{cartId}`、`#{buyerId}`）。用户从服务端登录态取得，价格从服务端报价取得，不信任客户端传来的金额。
3. 该例按 `min(面额, 合资格商品金额)` 计算**实际可减**，相同按券 ID 升序；只有一张券时取首行。同价的两个明细是两条业务行，单价乘数量后各加一次。限定券范围为空或只有零金额时不返回；全场券须明确是 `ALL`。
4. 展示时不要占券。提交订单时重新确认最新的行、优惠和用户券；生产需把最终报价确认和券状态条件更新放到业务事务中，或用版本防写入过期预览。不要在未核对旧配置语义时，把缺字段、迁移失败或空规则一概迁为全场券。

## 运行与核对

非 root Linux x86_64，需 Python 3（含 pip）、curl、dpkg-deb、sha256sum 和下载网络。脚本使用临时目录下载并校验 MySQL 8.0.46 和 libaio 的固定包，将 PyMySQL 1.1.2 装入独立目录，再启动仅监听 127.0.0.1 的临时库；不会连接配置过的实例。退出时清理临时实例和组件下载目录。不需要 Docker。

```sh
sh labs/mysql-coupon-scope/verify.sh
```

| 夹具 | MySQL 实测业务结果 |
| --- | --- |
| 10 元范围内 + 90 元范围外；另有未勾选商品和其他账号商品 | 满 100 元限品券 101/104 不出现；全场券 102 可减 10 元，零门槛限品券 105 面额 12 元但实际也只能减 10 元。 |
| 同 SPU 两条报价行，分别 25 元 × 2、50 元 × 1 | 两条都计入，正好 100 元；101/104 各减 15 元，101 排先。 |
| 99.98 元范围内；另一购物车无明细 | 满 100 两类券都不上榜；无明细没有候选。 |
| 另一连接把其中一条报价从 50.00 改为 49.99 元并提交 | 新查询合资格金额 99.99 元，满百券消失。旧预览不等于已锁价。 |
| 显式限品但无映射；只有零价匹配；其他用户的高面额券 | 均不出现。 |

两个对照：去掉范围条件会误发 101；把金额改成 `SUM(DISTINCT ...)` 又会漏掉正好 100 元的正确券。脚本直接对真实 SQL 的返回集合和排序断言。

**验证范围**　2026-12-08，OpenAI 云电脑 Linux x86_64、CPython 3.12.16、PyMySQL 1.1.2，真实 MySQL Community 8.0.46 / InnoDB、独立连接 TCP/TLS。仅合成数据和报价 SQL；未验证 Java Mapper、旧库迁移、发券核销、并发下单、叠券、优惠分摊、退款或线上数据量性能。上游参考：[MySQL 官方仓库](https://github.com/mysql/mysql-server) · [EXISTS 文档及示例](https://dev.mysql.com/doc/refman/8.0/en/exists-and-not-exists-subqueries.html) · [上游 EXISTS 测试](https://github.com/mysql/mysql-server/blob/mysql-8.0.46/mysql-test/t/subquery_exists.test) · [CTE](https://dev.mysql.com/doc/refman/8.0/en/with.html)。

回到 [限品优惠券场景](../../docs/scenarios/coupon-scoped-threshold.md) 或 [MySQL 组件](../../docs/components/database-connectivity.md#mysql-innodb)。
