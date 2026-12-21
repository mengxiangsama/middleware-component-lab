# MySQL 同款不同规格共享每日限购

**解决什么？** 同款衣服红色、蓝色各有库存。政策是每人每天最多买同款 2 件，而不是每种颜色 2 件。购物车里红 1＋蓝 2 应整单拒绝；分两次并发下单也不能买到 3 件。

**怎么用？** MySQL/InnoDB 中按 SKU 归并购物车行，再用服务端可信的 SKU → SPU 归属把同款数量求和。按「买家＋SPU＋业务日」条件占额度，按 SKU 条件扣库存，与订单一起提交。仅每单限制、不累计历史时，校验购物车内 SPU 合计即可，不需要每日用量表；按 SKU 限购则应保留 SKU 键，见[每日限购与跨天取消](../mysql-daily-purchase-limit/README.md)。

## 接到结算提交

1. 取已认证买家、服务端时间和购物车快照；校验数量，合并重复 SKU，解析可信 SPU 归属。示例固定北京时间日界、上限 2，SKU → SPU 在实验中不可变。
2. 插入买家＋请求键订单；同键同数量清单读原业务日及订单，同键改清单返回冲突。上面按 SKU 排序，重排或拆分同 SKU 的行不改变请求身份。若需拒绝也有稳定回执，应另存业务拒绝，本例不存。
3. 用 [DDL](schema.sql) 的唯一桶键为每个 SPU 初始化 0（已存在不重置），以 SPU 升序执行：
   ```sql
   UPDATE spu_usage SET used = used + ?
   WHERE buyer = ? AND spu = ? AND biz_day = ? AND used + ? <= ?;
   ```
   第一个和倒数第二个参数是该 SPU 本单合计，最后一个是服务端规则上限。更新不等于 1 行就回滚。再按 SKU 升序条件扣库存；任一行失败都回滚前面所有占用和订单。所有会修改这些行的入口应采用相同层次与顺序，事务内不请求外部服务。生产若可改 SPU 归属，要锁定并重验或按版本校验；服务端也应限制行数和数量。
4. 若规则变更但当天用量继续累计，不可把版本放进桶键导致用量清零。若业务明确换活动或换统计窗口才建立新桶；新旧规则切换时的并发裁决、取消返还和支付口径需另验。

## 运行与核对

```sh
sh labs/mysql-spu-daily-limit/verify.sh
```

非 root Linux x86_64、Python 3.9+（含 zoneinfo/系统时区）、pip、curl、dpkg-deb。脚本使用固定 MySQL 8.0.46、PyMySQL 1.1.2 和 libaio，启动一次性回环 TLS 库，退出清理，不需要 Docker。应用可用现有 MySQL 驱动。

| 2026-12-16 云端业务断言（CPython 3.12.16） | 结果 |
| --- | --- |
| 同一购物车红 1＋蓝 2 | 超过共享上限 2；不留订单或用量、不扣库存 |
| 两连接不同请求键，红 2 和蓝 1 | B 确实在 `data_lock_waits` 等 A 的 SPU 桶，两连接 ID 一一核对；A 成功、B 限购；红 5→3，蓝仍 6 |
| 凌晨同键重试／改规格 | 同内容回昨天；改单冲突，不占新日额度 |
| 新订单占两个 SPU 后第二个 SKU 缺货 | 两个额度、已扣的第一个 SKU 和订单全部回滚；当天全有货的新单再成功 |

[启动脚本](verify.sh) · [事务及实测断言](verify_spu.py) · [MySQL DML 上锁范围](https://dev.mysql.com/doc/refman/8.0/en/innodb-locks-set.html) · [8.0.46 官方 InnoDB 插入源码](https://github.com/mysql/mysql-server/blob/mysql-8.0.46/storage/innobase/row/row0ins.cc)。仅合成累计政策和真实单库，不表示实际项目的 `buy_max` 是累计规则。2026-12-16 这组断言未验证改版、取消、支付、HTTP、Spring 或压测；取消边界见下节。

<a id="cancel-original-hold"></a>

## 跨天取消：释放原业务日的 SPU 占用，不送今天额外名额

**解决什么？** 买家昨天订红、蓝各一件，今天又买了两件蓝色。取消昨天的待付款单时，要还原订单的红、蓝库存，但今天同款用量仍是 2；即使红色 SKU 后来被改归类，也不应给新 SPU 减额度。

**怎么用？** 若规则明确允许未付款取消返额，入单时在同一事务保存订单的 `biz_day`、按 SKU 的扣库存清单和按 SPU 的占用快照 `checkout_spu_hold`。在关单/主动取消入口，使用商家内部订单身份（示例为已确认买家＋原请求键），不要从当前购物车、当前归属或取消日期重算。单库已经有订单状态及占用时不需要为此增加 MQ；若额度规则明确规定取消不返额，则去掉返额度动作，但库存和状态仍按业务规则处理。

1. `SELECT ... FOR UPDATE` 锁原单；已取消就读原结果，不重复归还；已付款不走待付款取消。支付确认也必须锁/条件更新同一原单。这里只模拟支付已确认后的状态更新；真实渠道已扣款但本单已取消时，需要按支付对账/退款流程处理，不能当作没扣款。
2. 按 SPU 升序更新原桶，再按 SKU 升序恢复库存，最后标记取消后一次提交。桶扣回示例（数量绑定两次）：
   ```sql
   UPDATE spu_usage SET used = used - ?
   WHERE buyer = ? AND spu = ? AND biz_day = ? AND used >= ?;
   ```
   每个桶和 SKU 必须恰好更新一行，否则整单回滚并转核对。旧订单缺原占用记录时先查可信原流水，不用当前目录补猜；保留原订单与占用快照。样例信任事务内生成的不可变原快照，合计检查不能证明被改过的等量快照仍正确。
3. 提交结果不确定时，按原单查状态，不用新键重建订单。样例的 `submit` 返回原受理结果，不表示当前订单仍是待付款；当前状态应单独读订单。对应 MySQL 官方说明：[锁定读](https://dev.mysql.com/doc/refman/8.0/en/innodb-locking-reads.html)、[锁等待视图](https://dev.mysql.com/doc/refman/8.0/en/performance-schema-data-lock-waits-table.html)。

```sh
sh labs/mysql-spu-daily-limit/verify.sh --cancel
sh labs/mysql-spu-daily-limit/verify.sh
```

使用上面的同一固定安装脚本与发行包。[关联 DDL](schema.sql) · [提交与占用](verify_spu.py) · [取消、支付模拟和核对代码](verify_cancel.py)。

| 2026-12-21 OpenAI 云端 Linux x86_64 / Python 3.12.16 / MySQL 8.0.46 / PyMySQL 1.1.2 | 实测 |
| --- | --- |
| 昨天的红、蓝和另一个 SPU 各占 1，今天另买蓝 2，红改归属后昨日单先关 | 昨日旧 SPU 用量 2/1→0/0，今日仍 2；三个 SKU 库存 9/7/9→10/8/10。付款更新确实等待订单行后返回 0，同号重复关单与原下单重试不改账 |
| 今日单先付款，再让取消等待同一订单行 | 等锁后看到 `PAID`，今日用量及库存不变 |
| 第二个原 SPU 桶用量异常 | 已归还的第一个桶也回滚；库存不变，订单仍是 `PENDING` |

重现按买家和业务日查询 `spu_usage`、按 SKU 查询 `variant.remaining`，再按原键查询 `checkout.state`；脚本核对两种竞争中的阻塞连接与等待连接。未连接支付、HTTP、Spring 或生产。SKU→SPU 在每次入单期间视为稳定；旧 SKU 只在商品身份不变时按原 SKU 恢复。未验旧数据迁移、并发商品改归属、跨库库存或压测。
