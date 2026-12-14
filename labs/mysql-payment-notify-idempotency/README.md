# MySQL 支付回执：同笔重投和同单第二笔收款分开

**解决什么业务问题？** ¥19.90 的订单收到两条成功通知。它们可能是同一笔交易换了通知 ID，也可能指两笔不同的渠道交易。只按通知 ID 去重会误报或重复履约；只看「订单已付」又容易吞掉需要核查的第二笔。

**建议怎么使用？** 已有 MySQL 订单库时，在同一短事务里锁订单，分别比较通知 ID、渠道交易号与订单状态。首笔匹配收款使订单变为 PAID 并生成唯一待履约记录。同笔换通知 ID 仍然只记录通知；同单新交易只存待对账记录，不发货、不自动退款。

## 最少依赖与接入位置

- MySQL 8.0 InnoDB，[四张表](schema.sql)分别保存订单、通知 inbox、绑定到订单的渠道交易、按订单 ID 唯一的待履约 outbox。通知和交易分别用「渠道 + 商户 + 自己的编号」作为键，**正式唯一范围按真实渠道合同确定**，不要只凭示例。
- **回调适配层**先独立完成验签和可信渠道状态解析，解析真实商户订单参考到本地订单，金额精确转换成最小货币单位整数，币种一起核对。数据库处理器只接收可信、已确认成功的合成证据；不提供验签方法或支付渠道端点。
- **数据库事务入口**将 [处理逻辑](verify.py) 的 `post_capture()` 放在短事务内。这里用 READ COMMITTED、`SELECT ... FOR UPDATE` 和唯一键。通知已经存在则核对订单、交易、币种、金额，绝不覆盖；新通知先暂存，若与订单金额/币种或交易绑定冲突，整笔回滚。唯一键冲突后用新读取比较不可变记录；不能把所有重复键都映射成成功。
- **按交易区分效果**：同一交易与同一订单、金额和币种匹配时，即使换通知 ID 也只是重投。不同成功交易在第一笔已付款的订单上写一次 `PENDING_REVIEW`，不改变原交易或加入第二条 outbox。冲突也需要可追踪的对账/告警，不能单靠本例的回滚当作处理完成。样例不处理 CLOSED，已释库后的迟到付款另见[待对账方案](../../docs/scenarios/payment-notify-idempotency.md)。
- **提交后**才向通知来源按真实合同反馈；若提交结果不明，查原通知和交易，不以本地连接错误推断失败。Outbox 发布、下游幂等和实际对账是后续环节，不从数据库一行推断外部恰好一次。Java 项目可在 JDBC/MyBatis 服务事务按同一顺序执行，本轮客户端为 PyMySQL 而非 Spring。

## 运行并核对结果

Linux x86_64 非 root、Python 3/pip、curl、dpkg-deb。脚本校验固定 MySQL 包，独立启动回环 TCP/TLS 实例，不需要 Docker、渠道账号或线上数据库。

```sh
sh labs/mysql-payment-notify-idempotency/verify.sh
```

| 情形 | 验收 |
| --- | --- |
| 首笔写完即注入异常 | 独立连接读到 PENDING；通知、交易、待履约都为 0 |
| 同一订单 T-1 和 T-2 的成功通知同时进入 | MySQL 可观察到第二个连接等订单行锁；T-1 将 101 变 PAID，T-2 只记录待对账，101 仅一条待履约 |
| 同一通知重投，或给 T-1/T-2 换通知 ID | 重投与新交易分开处理；更换 ID 不增加交易、待对账或待履约效果 |
| 通知换金额或换订单、错币种或同交易换绑 | 拒绝并保留原记录；同一商户的 102 仍 PENDING |
| 另一合成商户独立使用相同文本编号 | 在示例所定义的范围内，订单 103 独立入账 |

2026-12-09，托管 Debian 13 x86_64、CPython 3.12.16、PyMySQL 1.1.2、MySQL 8.0.46 / InnoDB READ COMMITTED。只验证数据库处理已归一化的合成成功回执，未验证真实扣款、渠道验签、查单、退款、关单、实际履约投递或跨库。

官方资料：[MySQL 主键/唯一约束](https://dev.mysql.com/doc/refman/8.0/en/constraint-primary-key.html) · [MySQL 锁定读](https://dev.mysql.com/doc/refman/8.0/en/innodb-locking-reads.html) · [MySQL 提交与回滚](https://dev.mysql.com/doc/refman/8.0/en/commit.html)。


<a id="signed-notify-order-match"></a>
## 回调验签与真实 MySQL 入账的合成联调

**解决什么问题？** 回调已验签但签约应用、收款方、订单归属或实付金额不一致，不能因为签名有效就改订单。比如订单应付 ¥19.90，另一个合法签名声称 ¥19.91，应拒绝入账，而不是覆盖应付或发货。

**建议怎么使用？** 在 Java Web 接收入口，通过预先配置的渠道公钥做 RSA2 验签并核对当前入口的 `app_id`、`seller_id` 和可受理成功状态。用精确十进制转换后，把通过该入口检查的字段交给现有 MySQL 订单事务；该事务仍需要检查订单所属渠道/商户和金额币种，并按通知和交易分别去重。

1. [Java 验签](VerifySigned.java)使用 EasySDK 2.2.3 的 `Factory.Payment.Common().verifyNotify`。合成平台使用独立临时 RSA 密钥签名，服务端只信配置中的平台公钥；样例固定一个应用、一个收款方以及 CNY 契约，不从表单选择租户／签名算法。本例只受理 `TRADE_SUCCESS`；渠道的其他终态、账单核查和失败应答由实际接入约定补齐。
2. [测试桥](signed_bridge.py)在同一例程将已通过 Java 入口的结构化字段送给[原 MySQL 事务](verify.py)，不是把标准输出当网关或新增不验签端点。Java 入口使用预解析的 Map，未接 Web Controller；实际解析表单时必须按协议正确解码并处理重复字段、异常和证书轮换。事务中对照商户、金额和币种；登记到本地 outbox 不代表发货已成功。重复通知/同笔交易仍需使用原键。
3. 运行命令用原例的 [SDK 摘要依赖清单](../alipay-easysdk-app-timeout/artifacts.txt)，在 Linux x86_64 非 root 环境运行，需 Java 21 源码运行、Python 3/pip、curl、dpkg-deb、sha256sum。JVM 与 MySQL 用隔离合成数据，无外部账号。

```sh
sh labs/mysql-payment-notify-idempotency/verify.sh --signed
```

2026-12-13，托管 Debian 13 x86_64、OpenJDK 21.0.13.1、EasySDK 2.2.3／Kernel 1.0.12、CPython 3.12.16／PyMySQL 1.1.2、MySQL 8.0.46 InnoDB 回环 TLS。改签后金额与非预期密钥签名被拒；合法签名的错应用、错收款方、待付款状态、19.901 不进入 MySQL 入账。19.91 和同一收款方通知指向另一商户订单均在实际事务拒绝，inbox、交易、待发均为零，之前不匹配的通知不占掉后来正确通知的原键。正确的 19.90、原通知重投、另一个通知写作 19.9000，最终 2 条通知／1 笔实付／1 条待履约；另一商户仍 PENDING。未测试支付宝真实回调、解析、安全证书部署、通知应答协议、真实扣款或跨库履约。

[EasySDK 官方 API：verifyNotify](https://github.com/alipay/alipay-easysdk/blob/master/APIDoc.md)。

<a id="opaque-payment-keys"></a>

## 渠道原号只差大小写，为什么 MySQL 误判同一笔？

**解决什么问题？** 在渠道合同规定原号区分大小写时，同一订单的两次合格回调可能带来 `T-X9` 和 `T-x9` 两笔不同交易，金额却一样。如果 MySQL 唯一索引不区分大小写，第二次可能撞上第一笔，查到同订单和同金额就被当成重投，漏掉待对账。通知 ID 的唯一键也可能错误地冲突。

**怎么使用？** 先核对上游对 ID 的范围、字符集、长度与等价规则。若该渠道的号是按字节区分的标识，按已约定的编码取原字节，以参数绑定给 `VARBINARY` 列；保持 `(渠道, 商户, 通知号)` 与 `(渠道, 商户, 交易号)` 两套键，跨表关联、唯一索引和查单都使用相同规则。验签、订单、币种、金额和状态检查照常做。不折大小写、不 trim、不转数字；如果合同要求等价或不接受某字符，先校验并按合同显式规范化，不套用本例的区分规则。

1. **固定数据库约束。** [现有表结构](schema.sql)用 `VARBINARY(64)` 存通知和交易标识（64 是例程上限，不是支付渠道限制）。它不会像定长 `BINARY` 补字节，也不依赖默认字符排序规则。使用 Java JDBC 时用约定编码后的 `setBytes`，PyMySQL 例程直接绑定 `bytes`。不要用 SQL 拼接；若需要保留供人工查看的文本展示列，也不要让展示列成为去重键。本轮在 PyMySQL 中验证，未测新的 Java 映射。
2. **保持业务语义。** 逐字节同一通知且内容不变才重放；同通知换交易号仍冲突。同一交易另一个通知不多记。已付同单的另一笔合格交易只进入待对账，不再产生履约、不直接退款。商户和渠道是去重范围，不能全局只按交易号。
3. **检查旧表。** 用 `SHOW FULL COLUMNS FROM pay_trade`、`SHOW CREATE TABLE pay_inbox` 确认真实列与索引，而不是仅看服务端默认字符集。字符列是否忽略尾空格也取决于排序规则的 `PAD_ATTRIBUTE`；不能用统一 `LOWER`、`TRIM` 或笼统的 `_bin` 名称替代合同。若准备迁移，先用可信的已验签日志/权威流水核对被旧索引合并的号和历史绑定；只改列类型不会把漏记的交易找回来。不要根据差异直接补发货或退款。线上迁移和回灌不在本例范围。

```sh
sh labs/mysql-payment-notify-idempotency/verify.sh --opaque-keys
```

**2026-12-14 实测**（OpenAI 托管 Debian 13.7 x86_64、CPython 3.12.16/PyMySQL 1.1.2、MySQL 8.0.46 InnoDB 回环 TCP/TLS）：[真实唯一键和业务断言](verify_opaque_keys.py)。对照表使用 `utf8mb4_0900_ai_ci`，`T-X9` 与 `T-x9`、对应两条通知真实撞唯一键，小写查回大写原行；`utf8mb4_general_ci` 的尾空格对照相等，而该 0900 规则不等。使用原有字节键和真实回调入库逻辑后，同一合成订单第一笔 ¥19.90 正常记录，第二个号是另一笔同额待对账，订单仍只有一条履约记录。原样重放、同交易换通知、同通知换交易冲突、跨订单换绑拒绝、另一商户同号独立处理都验证。未接入真实渠道，示例不规定支付宝或任何平台的交易号规则。

[MySQL BINARY / VARBINARY](https://dev.mysql.com/doc/refman/8.0/en/binary-varbinary.html) · [排序规则名称与敏感性](https://dev.mysql.com/doc/refman/8.0/en/charset-collation-names.html) · [8.0.46 的字符集实现](https://github.com/mysql/mysql-server/tree/mysql-8.0.46/strings)。
