# 佣金结算重放，怎样保住两条流水又不多发一笔？

**解决什么问题？** 付款成功后先记待结算，结算时再转到可提现。同一次结算应扣一笔待结算、加一笔可提现。消息重投不能重复转账；两条正常流水也不能被一条事件唯一约束误去重。

**建议怎么做？** 按业务操作去重，按操作和流水方向唯一；余额更新和两条明细在同一个数据库事务里。项目用 MySQL 8.0 / InnoDB 时，优先采用下表已在 MySQL 验证的实现。结算不是重新计提，也不是对外发钱。以付款金额为基数的费率按实际合同确认，不用本例费率替代。

| 方案 | 适用条件与取舍 | 验证证据 |
| --- | --- | --- |
| MySQL / InnoDB 账户锁 + 操作主键与双流水 | 业务库是 MySQL；所有写入口先锁账户、后登记操作，只将 1062 按同键同内容判重 | [MySQL 8.0.46 实测](../../labs/mysql-commission-settlement/README.md)，真实并发、回滚及月报 |
| Java / MySQL：普通 INSERT 判重，不依赖 no-op upsert 行数 | Connector/J 的计数受连接参数影响；1205 要整笔回滚再重试，不留孤立业务标记 | [Connector/J 8.4.0 实测](../../labs/mysql-commission-settlement/README.md#jdbc-replay)，真实 InnoDB 锁超时 |
| PostgreSQL 操作主键、明细复合键及余额行锁 | 同库余额和流水；并发要保护同一账本，热点需控制锁等待，失败重试整个事务 | [PostgreSQL 实例](../../labs/postgres-commission-settlement/README.md)，含并发、回滚和真实记录核对 |
| MySQL 查费率必须明确存在 | 缺配置不计提、显式 0% 有决定；单写者对照 | [防止沿用上一笔费率](#missing-rate) |
| Python Decimal 每笔取整 | 已有付款文本和批准的费率，只解决取整口径；不保证余额、并发或重放正确 | [独立算术例程](../../labs/python-decimal-referral-credit/README.md)，不作为退款规则或联调证据 |
| MySQL 付款级待结算佣金冲回 | 规则按原费率和剩余实付取整，且尚未结算 | [部分退款独立实测](#refund-adjustment)，不改已结算或提现余额 |
| 跨库账本、已有数据迁移或外部提现 | 不直接复用 PostgreSQL 事务结论，先设计独立核对与恢复 | 未验证 |

[佣金列表翻页](../../labs/mysql-commission-settlement/README.md#grant-page)是读侧规则：真实发放一笔算一条，首页「未发放」摘要不占 50 条名额，也不计总数。按稳定结算日期和引用构造游标，独立验证结算发生在翻页间时不被新首行推偏。按月消费排的[邀请贡献榜](invite-contribution-ranking.md)是另一种排序，不直接用发放游标。

## 推广关系切换后才收到付款回调，佣金归谁？

若产品规定按实付时点归属，先锁定该笔经验证的支付，用实付时间匹配有效绑定和费率版本，记录永久的每笔决定；不要在回调时读取“现在的推广人”。[MySQL 归属例程](../../labs/mysql-referral-payment-time/README.md)验证早一毫秒归 A、恰在切换点归 B，同付款不重复计提；缺可信时间、历史缺口或重叠留待核对。该例只产出计提决定，未接入余额结转。若规则认首绑或下单时的快照，则按实际规则，不为适配本例改政策。

## 接入与核对

支付事件验签和验金额 → 用稳定付款业务键计提一次 → 结算批次或明细用另一类稳定键 → 锁定余额，原子写「待结算扣减 + 可提现增加」 → 月报按已计提流水汇总。不用通知投递 ID 或后台操作次数当入账主键。相同操作键但金额、费率或业务日期变了，应拒绝覆盖并核查原始凭证。支付层的[回调幂等](payment-notify-idempotency.md)和佣金账本是两个边界，本轮没有把回调、Broker、账本和提现串联。

```sh
sh labs/mysql-commission-settlement/verify.sh
# 在 Java 21 用 Connector/J 独立核对驱动行为
sh labs/mysql-commission-settlement/verify.sh --jdbc
# 用真实结算数据核对首屏摘要、总数及翻页
sh labs/mysql-commission-settlement/verify.sh --page
# PostgreSQL 替代方案独立验证
sh labs/postgres-commission-settlement/verify.sh
python3 -B labs/python-decimal-referral-credit/verify.py -v
```

**MySQL 8.0.46 / PyMySQL 1.1.2，2026-12-08**：InnoDB 默认 REPEATABLE READ。在不同连接核对回滚、并发等待及同键改额，重放一次有效、结算两条流水，月计提 2 分。不同结算号抢同账户金额时，后来的事务重新判定余额不足并回滚。只用合成数据，无资金、退款或提现操作。

**另一套真实引擎的独立证据**：2026-12-08，PostgreSQL 17.8 / psycopg 3.3.2：合成两笔 1.99 元按每笔 1% 截分，待结算共 2 分。中途故障回滚仍 2/0；重放只完成一次，余额 0/2，结算两条流水。不同单号竞争相同余额时也不会超转。同键改金额拒绝，月报只算已计提 2 分。Python Decimal 3.12.16 独立复跑，按月先相加再算的错误对照是 3 分。未验证真实费率阶梯、生效日期、退款、对外提现及跨库迁移。[待办](backlog.md)

## 打开的佣金对账清单，如何不被补录旧日期改掉？

这和上文允许刷新看新数据的实时列表不同。最大自增 ID 不等于提交顺序：编号 101 还未提交时，102 可以先入账；即使后一页仍限制 ID≤102，晚提交的 101 也会混进清单。只追加的同库实发投影可把“已发布序号”与行在同一账户锁内提交。打开清单时固定该序号和筛选条件，每页及真实总数都使用它；刷新才看见补录。原首页的 50 条实发及可选待发卡不变。

[MySQL 实测](../../labs/mysql-commission-export-fence/README.md) · [固定范围和发布代码](../../labs/mysql-commission-export-fence/export.py)。`sh labs/mysql-commission-export-fence/verify.sh`：错误截点总数 4→5；固定清单仍是 4 笔/¥10，新清单 6 笔/¥21。真实锁等待和回滚，示例不发钱、不碰线上。

<a id="exact-credit-total"></a>
## 逐笔佣金正确，合计或全额冲回却丢分

若错误发生在计提时，先查[单笔异常与非有限值](#credit-defaults)。

若账本使用整数分，固定期间和账户后直接汇总分。Python 读取两位 Decimal 时，低精度上下文会影响加法和取负。在对账任务中用[整数分汇总](../../labs/python-decimal-referral-credit/verify.py)，经批准的全额冲回沿用原入账金额精确取负。部分退款另按下方合同规则处理。

[接入与输出](../../labs/python-decimal-referral-credit/README.md#exact-credit-total) · [低精度断言](../../labs/python-decimal-referral-credit/verify_totals.py)。2026-12-25 CPython 3.13.7 实测 1.23 加 0.01 得 1.24，冲回首笔后余 0.01。仅验证已去重的合成流水算术，不覆盖数据库事务或退款审批。

<a id="refund-adjustment"></a>

## 部分退款怎样冲回尚未结算的佣金？

若产品规定按剩余实付和原费率截到分，锁定原付款，用累计已确认退款重算整笔剩余目标，而非把每次退款独立取整。从旧目标扣到新目标的差额才是本次冲回；按原退款号记录零差额与重试结果。示例两次各退 ¥0.50，待结算从 ¥1.99 到 ¥1.99 再到 ¥1.98；重复成功通知不再扣，已结算留待核查。

[MySQL 运行命令与可验证流水](../../labs/mysql-commission-settlement/README.md#refund-adjustment)。这里只计算并登记应冲回多少待结算佣金，不回答[退款能否发出、剩余额度、支付渠道状态](partial-refund-budget.md)，此单独用例不联调结转、提现和真实支付；同库结转竞争参见下节。

<a id="refund-release-race"></a>

## 退款确认和佣金结转在抢同一笔付款

同库、按付款整笔结转时，两条路径按「原付款 → 佣金账户」顺序加锁。退款先提交，按扣回后的 198 分结转，另一笔的 1 分继续待结算；结转先提交，晚退款进入待核对分支，示例不直接追回 199 分。重复退款和结转均按原身份返回历史结果，净额 0 不写假转账。

[MySQL 同库联调和命令](../../labs/mysql-commission-settlement/README.md#refund-release-race) · [事务与断言](../../labs/mysql-commission-settlement/refund_release.py)。真实主键锁分别验证了两种顺序，账户流水与付款级净额在一个事务更新；已结转追缴、持久化财务任务和真实提现未验证。

<a id="late-refund-review"></a>

## 结转后收到已确认退款，怎样留给财务核对而不动余额？

用原退款号登记独立可查的待核对凭证，不从可提现里直接扣钱。待结算冲回和已结转核对共用退款唯一键，防同号跨付款重入；同内容重送返回原结论。财务列表按待核对状态筛，不把这笔退款当作已冲回。一旦已有余额入账，纠错和实际追缴走另外的批准账务流程。

[运行与核对](../../labs/mysql-commission-settlement/README.md#late-refund-review) · [凭证表](../../labs/mysql-commission-settlement/refund-adjustment.sql) · [退款入口](../../labs/mysql-commission-settlement/refund_adjustment.py) · [结转竞争及回滚实测](../../labs/mysql-commission-settlement/refund_release.py)：结转后仍为 199 分，两条不同退款各留一条待核对；重送不多记。未验实际财务结案或打款。

<a id="refund-review-close"></a>

## 晚退款核对确认不追缴，结案不动已结转余额

保留原退款凭证，另存按原退款号唯一的 `NO_RECOVERY` 决议。财务入口验权限和证据，事务内锁原凭证，重复同内容返回原记录，竞争或变更证据不覆盖。待办排除已结案；晚退款回调重送不得重开。实际追缴要另走审批入账。

[接入、命令和实际结果](../../labs/mysql-commission-settlement/README.md#refund-review-close) · [结案表](../../labs/mysql-commission-settlement/review-close.sql) · [争锁与核账](../../labs/mysql-commission-settlement/review_close.py)。MySQL 8.0.46 验证两条待办中只关一条、回滚不消单、重复不多记、余额仍 199 分；未验证真实财务系统。

<a id="batch-release-queue"></a>

## 批量结转先跳过锁住的付款，下一轮怎样补回来？

**按已确认的资格时间领待办，不保存越过锁行的永久游标。** 多个任务可用 MySQL `SKIP LOCKED` 先做其他付款，每笔独立提交，下一轮从仍待结转集合重扫。空批可能是锁住，不是结算已齐。一个请求只处理一笔时沿用[原付款锁路径](#refund-release-race)。

[接入和运行](../../labs/mysql-commission-settlement/README.md#batch-release-queue) · [索引](../../labs/mysql-commission-settlement/queue-release.sql) · [领取与结转](../../labs/mysql-commission-settlement/queue_release.py) · [实测断言](../../labs/mysql-commission-settlement/verify_queue_release.py)。MySQL 8.0.46 实测 B 先结 10 分、C 零分结案、A 退款后再结 198 分，拥有完整业务回执。只验本地账本，不是结算日封账或真实打款。

<a id="missing-rate"></a>

## 费率查不到，为什么 B 还计提了 A 的比例？

同一 MySQL 连接里，`SELECT INTO @rate` 查无行会留旧值并报 1329 警告。A 已有 200 基点，B 未配置，旧做法误记 B 200 分。首笔按普通结果集判断确实存在费率，缺失就不计提、转对账；C 显式 0 基点保留零决定。回放按原决定不重新读比例；多个写者仍需账户锁与原号判重。

[实测教程](../../labs/mysql-commission-missing-rate/README.md) · [运行命令](../../labs/mysql-commission-missing-rate/verify.sh) · [真实 MySQL 断言](../../labs/mysql-commission-missing-rate/check.py)

<a id="valkey-exact-posting-cursor"></a>

## 佣金缓存用大整数当分数，第二页怎么少了一条？

MySQL 已有合适索引就直接按数据库游标查。若已有 Valkey 实发投影，发放序号是长整数时，不要塞进双精度 score；用固定宽度的序号加引用作为成员，全体 score 为 0，以同一账户和索引版本的完整成员做排他续查。刷新看新发放；固定对账清单仍用上面的权威数据库方案。

[依赖、命令和验证](../../labs/valkey-warehouse-leaderboard-ties/README.md#exact-posting-cursor) · [Valkey 前后对照](../../labs/valkey-warehouse-leaderboard-ties/verify_lex_cursor.py)。三笔实发合成数据，旧查询漏 1，修正分两页共返回 3；未连 MySQL 或现网。

<a id="month-close-boundary"></a>
## 月末跑佣金任务，能立即封存整月账单吗？

不能只看日历或任务状态。先按保存的结算年月和业务时区取 `[本月首日零点, 下月首日零点)`。表内使用业务生效时间，不用任务执行时间；时钟到结算边界且权威来源能证明明细版本完整覆盖这个范围，才可封存。重跑仍按原月份计算，不取机器当前月份。账期已过但来源尚未收齐时标记待关账，不当作零佣金。

[JDK 21 日期边界与注入覆盖凭据的实测](../../labs/jdk-monthly-settlement-anchor/README.md#month-close-boundary) · [运行代码](../../labs/jdk-monthly-settlement-anchor/MonthClose.java)。末尾前 1ms 的记录在原月，恰好截止的记录只进下月；覆盖落后 1ms 也不放行。实际 MySQL 封存与回执仍需要独立事务，本例不声称已联调。

<a id="credit-defaults"></a>

## 为什么佣金按单截分抛 Inexact，或大额付款算出 NaN？

**建议** 在付款成功、写待结算流水之前，先按合同验证金额，再用独立的 [earned_credit](../../labs/python-decimal-referral-credit/verify.py) 计算。这里仅针对人民币两位小数、每单 1% 向下截分。已有整数分时也可直接用非负分数整除 100，避免引入十进制上下文。可变费率或退款必须另按合同处理。

只设精度会继承进程的默认异常和指数范围。正常截分会丢弃尾数，允许这一步舍入，但非法计算和溢出应立即失败。异常或非有限值禁止入账，不能当成零元。修正后先查原付款是否已记账，未记账再按原合同和原操作键重试，已错记的交财务复核。并发防重仍由业务库负责。

在仓库根运行 `python3 -B labs/python-decimal-referral-credit/verify_totals.py`，核对 1.99 元计提 0.01 元，100000.00 元计提 1000.00 元。[回归脚本](../../labs/python-decimal-referral-credit/verify_totals.py) · [修复前后与边界](../../labs/python-decimal-referral-credit/README.md#credit-defaults)。2026-12-26，CPython 3.13.7 本地计算，未联调数据库和支付渠道。
