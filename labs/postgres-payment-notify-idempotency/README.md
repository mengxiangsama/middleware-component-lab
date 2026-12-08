# PostgreSQL 支付通知：重复、冲突和新事件分开处理

## 解决什么业务问题？

渠道可能对同一笔支付重投，也可能出现同一事件 ID 绑定了不同金额或订单。只按订单号覆盖会把冲突认作成功，只按事件 ID 去重又挡不住同一已付订单收到另一个事件 ID 后第二次发货。目标是同一支付事件能安全重试、冲突保留旧记录、每笔订单至多新增一条待履约记录。

## 建议怎么使用？

1. 在进入数据库处理器前，按渠道合同验签、核对商户和支付状态，把金额从十进制文本**精确**转成整数分并明确币种。数据库例程只接收这样的已归一化输入，不提供真实支付回调接口。
2. 同一事务按订单 ID 锁定订单，核对订单金额和币种；用适合实际唯一范围的键记录通知。示例只有单一商户，键是 `(provider, event_id)`。使用唯一键和 `ON CONFLICT ... DO NOTHING`，用已有行比较订单、金额、币种：字段相同是重投，不同是冲突，绝不覆盖旧通知。
3. 仅 PENDING 订单可以原子迁移为 PAID，在同一事务插入待履约 outbox（订单 ID 唯一）。出现另一事件 ID 但订单已 PAID 或 CLOSED 时，此例记录待核查，不再履约。这不能判断渠道有没有发生第二次扣款；实际要走渠道查单、对账和人工规则，再按业务决定是否退款。事务提交后才向通知发送方确认已接收。
4. 运行需 Linux x86_64、非 root、Python3.12、curl、pip、unzip 和 tar。脚本校验固定 PostgreSQL 17.8 包且只启动独立回环实例，不接真实渠道。

```sh
sh labs/postgres-payment-notify-idempotency/verify.sh
```

## 实测与业务结果

2026-12-08，Debian 13 x86_64 / CPython3.12.16 / PostgreSQL17.8 / psycopg3.3.2；[verify.py](verify.py) 使用第三连接观察两个重复通知用例实际等待同一订单行锁。相同通知产生一条 outbox；不同事件命中已付订单进入待核查，不产第二条。变金额、换订单复用同一事件、错币种被拒。已关闭仍保持 CLOSED；异常模拟在提交前退出，另一连接读到 PENDING 且找不到 inbox 和 outbox，重试成功后仅一条。只验证数据库路由和待履约记录，不验证第三方签名、真实支付扣款、履约消息发送或跨系统恰好一次。

见 [支付回调重复与冲突](../../docs/scenarios/payment-notify-idempotency.md) · [PostgreSQL INSERT 与冲突](https://www.postgresql.org/docs/17/sql-insert.html) · [PostgreSQL 行锁](https://www.postgresql.org/docs/17/explicit-locking.html#LOCKING-ROWS)
