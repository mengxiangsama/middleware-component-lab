# MySQL 支付双唯一键冲突：相撞不一定是同一笔

## 这个组件在项目中解决什么问题

商家已登记订单 O1 / 渠道交易 T1，以及订单 O2 / 渠道交易 T2。传入 O1 / T2 时，订单键和渠道交易键分别命中两条记录。若把任何重复都当重投，用 `INSERT ... ON DUPLICATE KEY UPDATE state='PAID'`，可能推进其中一笔错误订单。目标是两笔都不动、不发履约；只有原单原交易原金额的完成记录才能走幂等分支。

## 怎么使用

1. MySQL 8.0 / InnoDB。收到已完成上游业务核对的交易后，用可信商家作用域绑定两个唯一键。本例分别是「商家＋订单号」和「商家＋渠道交易号」；生产多渠道按真实外部作用域加字段。同一单允许多笔付款时，不能照搬一单唯一的模型。
2. 在事务中用普通 INSERT 写明细。只对 1062 查两个唯一键对应的记录，不依赖索引检查顺序；两键必须共同识别唯一已完成的同一条记录，再比金额。有两条、只对一个键、金额不符或状态不符时不推进，交给对账。生产还要处理事务死锁、断线未知和外部履约去重。
3. 新的正常支付在同库事务写入一条待履约事件；命中完全相同的重投则回原结果，不新增事件。下游再按业务键消费。示例不做授权单转实付的业务转换，也不处理回调接入或真实渠道。

重复键分支的最小核对（参数由驱动绑定）：

```sql
SELECT order_key, trade_key, cents, state
FROM payment
WHERE shop = ? AND (order_key = ? OR trade_key = ?)
FOR UPDATE;
```

## 怎么核对结果

非 root Linux x86_64、Python 3、pip、curl、dpkg-deb 和下载网络。脚本启停隔离的真实 MySQL。

```sh
sh labs/mysql-payment-dual-unique/verify.sh
```

托管 Debian 13、MySQL 8.0.46、Python 3.12.16 / PyMySQL 1.1.2。旧语句实际错误推进一条（测试不依赖选中哪条）；新路径拒绝交叉命中、单边命中及改金额重投。原两条仍 AUTHORIZED，无事件；O3/T3 正常入库后按原号重放，独立读只见一条履约待办。未联调真实支付、外部队列、生产迁移或并发压力。

[MySQL ON DUPLICATE KEY UPDATE](https://dev.mysql.com/doc/refman/8.0/en/insert-on-duplicate.html) · [MySQL 上游 insert_update 测试](https://github.com/mysql/mysql-server/blob/mysql-8.0.46/mysql-test/t/insert_update.test)
