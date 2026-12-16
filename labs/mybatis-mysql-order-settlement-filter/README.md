# MyBatis + MySQL：零现金不是未完成

**解决什么？** 运营筛合成订单的「未完成」。待支付新单可能默认记 0，积分订单完成也可能是 0；老单缺失金额可能是 NULL。按 `> 0` / `IS NULL` 分组会漏掉 0；改成「空或零＝未完成」又会把成功的积分单放进去。

**怎么用？** 筛「订单进度」读有权威来源的结算状态；筛「记录的现金金额」才用正数、明确记零和未知三个条件。MyBatis XML 把两者做成独立可选条件，每条条件都自己写 `AND`，不要让展示口径替代订单状态。

1. 新接口用两个枚举，如 `outcome=PENDING|COMPLETED|REVERSED|UNKNOWN` 与 `cash=POSITIVE|ZERO|UNKNOWN`；可选条件缺省时才不加该条件。服务端从身份/授权取会员范围，校验枚举，XML 使用 `#{...}` 绑定而不是拼接请求字符串。
2. [样例表结构](schema.sql) 将结算证据按原订单唯一关联，缺行保留为未知。接实际业务时映射已确认的扣账/冲正和订单状态，不要直接照抄合成字段；如果一个订单有多条流水，先核对并归约为每单唯一有效结果，再关联，不能直接连接后分页。
3. `cash=ZERO` 在本例**只表示字段记了 0**，不是「已确认无现金支付」，默认 0 也会命中。若产品要「确认无现金实付」，应从可信结算证据读取实际扣款而不是该字段；正数为原记账金额也不等于退款后净额。未确认口径前，别把已有 `isPay` 无声换义。
4. 将 [Mapper XML](Orders.xml) 放进项目的 mapper（改 namespace 和模型），在配置中加载。MyBatis 把独立条件合成查询，MySQL 返回真正匹配的订单 ID。仅筛一个结算维度时可以省另一个参数，但会员范围始终保留；脏数据及老单待核对不要自动归入待付款。

## 运行与核对

```sh
sh labs/mybatis-mysql-order-settlement-filter/verify.sh
```

非 root Linux x86_64、JDK 21（java、keytool）、Python 3.9+、pip、curl、dpkg-deb。下载固定 MySQL 8.0.46、PyMySQL 1.1.2、MyBatis 3.5.19、Connector/J 8.4.0，不需要 Docker 或 Maven。2026-12-16 在 OpenAI 托管 Linux x86_64、JDK 21.0.13.1 实测 Java Mapper 到一次性回环 TLS MySQL。

| 会员 42 的核对 | 实际订单 ID |
| --- | --- |
| 旧「正数」与「NULL」 | 正数 [4,5]；NULL [1,6,9]；零值 2、3、8 均被遗漏 |
| 把 NULL 或 0 当未完成 | [1,2,3,6,8,9]，误收完成 3、9 和未知 6、8 |
| 独立结算证据 | 待处理 [1,2]；完成 [3,4,9]；已冲正 [5]；历史未知 [6,8] |
| 同时筛完成和现金字段 | 记零 [3]；正数 [4]；未知 [9]；会员 99 的 7 未混入 |
| 两个动态条件缺 AND | MySQL 实际报 1064；修复两条件可同时使用 |

[启动脚本](verify.sh) · [数据库启动和接线](run.py) · [Java 断言](Verify.java) · [MyBatis 动态 SQL](https://mybatis.org/mybatis-3/dynamic-sql.html#trim-where-set) · [MySQL NULL 和零](https://dev.mysql.com/doc/refman/8.0/en/null-values.html)。仅合成读查询，不是生产数据、实际积分扣款、渠道、净额或历史迁移实测。
