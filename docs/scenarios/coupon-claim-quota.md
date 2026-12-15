# 发券：每人限领、活动总量和请求重放分开判断

**解决什么问题？** 活动剩两张，每人限领一张。A 并发的两个不同领券请求只应成功一个，B 还能领剩下的；如果 A 重试原请求，活动售罄后也要拿回原券。

**建议怎么使用？** MySQL 同事务锁活动、查原请求、检查会员已领和活动已发；只有真的新发券才增加成员和活动计数。服务端从会话确定会员和租户，用原请求号恢复成功回执，不能把会员重复请求换成扣总额度。

| 路径 | 要点 |
| --- | --- |
| MySQL 单活动锁 + 三个账目 | 推荐先实现。易查原请求且在一库提交，热活动吞吐需评估。 |
| 预分配额度或异步排队 | 作大活动候选；要额外处理公平、回放和恢复，未验证。 |
| 注册自动发券、订单退券 | [CDC 重投](signup-coupon-cdc.md)和[原占用退还](order-unpaid-timeout.md#timeout-coupon-return)是不同路径；两个发券入口若共享额度，需要统一写入契约。 |

[真实 MySQL 运行结果与接入](../../labs/mysql-coupon-claim-quota/README.md) · [领券事务与争锁](../../labs/mysql-coupon-claim-quota/check.py)。示例不定义生产的额度字段、有效期与人工补发规则。

## 领取后计时：把每张券的截止时间随回执存下来

**解决什么？** 领取后 24 小时是每张券从自己领取时起算；固定截止则是所有同批券同一时点。改模板后重新提交原请求，不能把原券悄悄延长。

**怎么用？** 若规则只对新发券生效，同一 MySQL 事务保存券、配额、规则版本与计算好的 UTC 截止时间。原请求重试查回执，券包和结算消费这张券的截止；退回原占用也不续期。若业务要求明确追溯改期，应另外设计，不在读取旧券时重算。

[真库运行与结果](../../labs/mysql-coupon-claim-quota/README.md#grant-validity) · [事务和断言](../../labs/mysql-coupon-claim-quota/verify_validity.py) · [有效期表结构](../../labs/mysql-coupon-claim-quota/validity.sql)。原配额实验没有涉及有效期；这个追加实验只验证同库发券和简化消费 SQL。展示分页见[券包到期](coupon-wallet-expiry.md)，待付款订单取消见[同库退原占用](order-unpaid-timeout.md#timeout-coupon-return)。
