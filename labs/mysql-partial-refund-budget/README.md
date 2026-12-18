# MySQL 8.0 与 8.4 如何锁住同一原付款的退款额度

**解决什么业务问题？** 原付款实付 99.99 元，两个不同商品行同时申请 60.00 和 40.00 元。只能接受其中一条，已经发出但状态未知的退款必须继续占用额度。

**建议怎么使用？** 建立[原付款和退款申请表](schema.sql)。售后入口使用服务端确定的整数分、原付款归属和稳定内部申请 ID。用 [运行代码](run_lab.py)中的短事务先锁付款，再读取已占用及已成功金额；同 ID 同金额返回原状态和引用，同 ID 不同金额拒绝。不同商品行不分开守总上限。非退款业务允许的其它金额或优惠分摊还需另做行级校验。

需要按件处理零分退货，或 Python 服务返回退款已更新、台账却没变时，先看[验收和末件结算](#mysql-zero-return)。新版现金入口也会查询 `zero_cash_return`，使用本目录配套的新库表结构。

## 事务与渠道边界

- 所有占用、未知、成功及失败写入都用同一个 `SELECT … FOR UPDATE` 路径锁付款主键，再写退款行。示例在 READ COMMITTED 下锁后读台账；不要移除锁，也不要先读取一个旧快照再据此写入。生产环境禁止旁路写入或原付款金额被任意修改。只接受确认已扣的原交易。
- 先提交本地 `HELD`，再在事务外调用渠道，避免将网络耗时放进锁。生产需给待发申请加可恢复的发送任务，进程可能在提交前后断开。超时变 `UNKNOWN`，继续占额度，先查同一渠道退款号；是否可安全重发取决于实际产品的幂等与查询约定。不能看到超时就创建新退款号。
- 权威成功将额度从占用移到已退；明确终态拒绝才释放。这个实验用合成的已验信息进入事务，验证交易、币种、渠道退款号和金额一致。矛盾终态返回待对账，但例程不建对账队列、不覆盖终态。真实渠道如果仍可能成功，不能按最终拒绝释放；重复已拒绝的申请也不会重新占。
- 数据库内预算防护不是批准外部退款。真实场景另需退款权限、实际商品/运费金额校验、渠道签名、审计及人工异常处理；本实验不收付款、不调用第三方。

## 最小运行与核对

Linux x86_64 非 root、Python 3（含 pip）、curl、dpkg-deb 和 sha256sum。脚本独立下载并校验固定 MySQL 和 libaio，隔离安装 PyMySQL，启动只监听回环的 TLS 测试库；退出清理下载和库，不需 Docker。

```sh
sh labs/mysql-partial-refund-budget/verify.sh
```

| 用例 | 实际结果 |
| --- | --- |
| 第一条 6000 分占用未提交，另一条申请 4000 分 | 在 `performance_schema` 观察到另一连接确实等待原付款主键；提交后 4000 不足，未写入申请。 |
| 第一条超时，同 ID 重放或换了金额 | 未知仍占 6000 分，同 ID 重放返回原引用，改 5999 分被拒；退款号、交易号、币种、金额不符均不动账。 |
| 6000 分成功、重复终态；新申请写后故障 | 已退一次，剩余 3999；故障回滚不吞额度。 |
| 3999 分待查、后获权威拒绝；旧拒绝后又来成功证据 | 待查时连 1 分也不能超；明确拒绝放出 3999，矛盾证据转待查不覆盖。另一次已授权的测试申请最终补齐 3999，已确认合计 9999。 |

2026-12-08，OpenAI 托管 Linux x86_64 / CPython 3.12.16 / PyMySQL 1.1.2 / MySQL Community 8.0.46 InnoDB，独立 TCP/TLS 连接与真实行锁。仅验证单付款单库、本地状态和金额，不验证渠道、网络断连、Outbox、商品行分摊、跨库、吞吐或线上数据。[MySQL 官方锁定读](https://dev.mysql.com/doc/refman/8.0/en/innodb-locking-reads.html) · [隔离级别](https://dev.mysql.com/doc/refman/8.0/en/innodb-transaction-isolation-levels.html) · [返回场景](../../docs/scenarios/partial-refund-budget.md)。

<a id="line-allocation"></a>

## 用了限品券和整单满减，退一件该退多少钱？

**下单时把每条商品行的原价、分到的券、分到的满减、实付和原件数一起记下来；退款只用这份快照，不按今天的优惠重算。** 同一行分次按件退款，先算新累计应退，再减已成功金额；最后一件补齐尾差。原付款额度和商品行数量都要守住：同一行有未决退款时，后续先等该笔查清，不临时猜它成功还是失败。

### 在项目哪里接入

1. **订单结算**：报价已选定优惠后再做分摊。此例先把限品券分给适用商品，再按各行券后净额分整单满减。不适用券的商品仍可分得整单活动。每笔优惠先按整数分比例取整，再按余数从大到小补分，相同余数用稳定行 ID 排序。校验各行净额非负且合计等于原付款；真实项目按已确定的活动、取消和退款条款选择分摊基数，不把这套比例作为通用规则。
2. **MySQL**：保存[行快照和退款申请明细](line-schema.sql)，复用[原付款与金额台账](schema.sql)。售后入口先核对调用者对付款、商品行和申请的权限，再在短事务内锁原付款主键。先查稳定申请 ID；同 ID 同行同数量返回已存的现金退款号与金额，零分退件则返回本地状态且无渠道号。改行或改数量拒绝。行未决就暂缓新申请。不允许售后流程改快照。以整数分计算 `floor(行实付 × (现金成功件数 + 零分验收件数 + 本次申请件数) / 原件数) − 已成功退款分`，检查剩余件数及原付款额度，金额预占与行申请一起提交。
3. **支付适配器**：提交后才由可恢复的待发任务使用原退款号和已冻结金额发起或查询；结果未知继续占用，明确失败才释放；权威成功计入已退金额和数量。不同商品行不必等另一行的外部结果，但共享同一付款金额上限。算得零分默认拒绝建单。允许先收货时显式开启[本地退件验收](#mysql-zero-return)，不发零元渠道请求。
4. **核对和迁移**：对齐支付实扣、行实付之和、退款台账及各行已退件数。用同一组成功退款行汇总金额和数量；旧订单缺行分摊或已退款找不到所属行时，先对账补齐，不能直接按现价生成历史快照。部分退款后是否收回整单优惠、退券、退运费、退税或赠品联动要另定规则。

### 运行与验证

环境与上面的 MySQL 实验相同；运行 [line_allocation.py](line_allocation.py) 的事务和验收：

```sh
sh labs/mysql-partial-refund-budget/verify.sh --line-allocation
```

| 商品行 | 件数 | 行原价 | 券分摊 | 满减分摊 | 行实付 | 实测分次退款 |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| 20（适用券） | 2 | ¥50.01 | ¥5.01 | ¥8.99 | ¥36.01 | ¥18.00 + ¥18.01 |
| 30（适用券） | 3 | ¥50.01 | ¥5.00 | ¥9.00 | ¥36.01 | 先退两件 ¥24.00，再退一件 ¥12.01 |
| 40（不适用券） | 1 | ¥9.99 | ¥0.00 | ¥2.00 | ¥7.99 | ¥7.99 |
| 合计 | 6 | ¥110.01 | ¥10.01 | ¥19.99 | **¥80.01** | **¥80.01** |

2026-12-09，在托管 Debian Linux x86_64 / CPython 3.12.16 / PyMySQL 1.1.2 / MySQL 8.0.46 InnoDB READ COMMITTED 回环 TLS 实测。第 20 行第一笔 ¥18.00 未提交时，另一申请实际等待原付款主键；提交后同一行因未决不能新增。等待权威结果期间第 30 行可以退两件；第 20 行明确失败后，另一笔重新核算仍是 ¥18.00，最后一件为 ¥18.01。独立连接核对每条行快照没有被改，全部成功金额、数量逐行对齐；同 ID 重放、重复终态、失败回滚、预算不足、越量和多一分都没有多退。两条原价相同的券适用行在反转输入后仍分到同样尾差，付款差一分拒绝保存。

本例未调用支付服务，最终状态由合成证据提供；不验实际到账、Java 实现、运费税费、自动追回优惠或退券。单行舍入算法另见 [JDK 累计尾差](../jdk-biginteger-partial-refund/README.md)，原报价计算见 [MySQL 限品券与整单满减](../mysql-coupon-scope/README.md#order-promotion)，不能把三个独立验收当成生产流程全链路。参考 [MySQL 精确数学](https://dev.mysql.com/doc/refman/8.0/en/precision-math.html)与 [InnoDB 锁定读](https://dev.mysql.com/doc/refman/8.0/en/innodb-locking-reads.html)。

<a id="mysql-zero-return"></a>
## 退两件算出零分，MySQL 怎样等验收再给末件退款？

**解决什么业务问题？** 甲行三件，原价 301 分，抵扣 300 分。先退两件时 `floor(1 × 2 / 3) = 0`。若丢掉这次退件，最后一件还会算出 0 分。另一行已发起 999 分退款，结果未明，全单实付只有 1000 分。

**建议怎么使用？** 同一 MySQL 库能锁原付款、所有写入方都遵守相同记账规则、仓库每次只裁定一个申请时，使用独立退件表。没有可靠验收凭证就保留默认拒绝或暂停已在途的申请。只需试算、已有 H2 或需要多行原子申请时，比较[零分退件选型](../../docs/scenarios/partial-refund-budget.md#zero-cash-return)。

### 接入顺序

1. 新库按顺序执行 [schema.sql](schema.sql)、[line-schema.sql](line-schema.sql)。验收还加载 [dispatch-schema.sql](dispatch-schema.sql) 检查误派发。现金账仍只收正额。即使只走现金入口，新版也会查询 `zero_cash_return`。旧库要先补表和外键、核对历史件数、升级全部写入方，才能开放新入口。未实测旧库迁移或新旧服务混跑。
2. 授权后由售后服务生成稳定申请号，使用 [transaction](run_lab.py) 的 READ COMMITTED 短事务，先锁原付款再查申请。按[行快照](line_allocation.py)计算 **有效件数 = 已成功现金申请件数 + 已验收零分件数**。本次分数为 `floor(行实付 × (有效件数 + 本次件数) / 原件数) − 本行已成功现金分`。实付和累计件数不一致先对账。不要在锁内等待仓库或渠道。
3. 零分默认返回 `zero_cash_requires_policy`。开启后写 `AWAITING_RETURN`，不生成渠道号。待验的行暂停下一笔，其他行仍可用剩余额度。只有 `ACCEPTED` 计件，`REFUSED` 原号封存。再次申请用新号。关闭新申请开关也要继续读取待验和已验件数。
4. 在仓储适配器验真后传入[不可变凭证](zero_return.py)，绑定付款号、申请号、行、件数、唯一凭证号和最终结论。同一凭证重放返回 `duplicate`。不同申请争用凭证依靠全表唯一索引，冲突返回 `needs_reconciliation`。保留原状态，人工核实，不覆盖。此例不支持一张仓单对应多笔申请。
5. 末件为正额时按原付款减已成功、已冻结和未知额。用 [apply_evidence](run_lab.py) 落账，只有可信终态拒绝才释放占额。锁超时或死锁时先回滚，重新开事务按原号有限重试。提交结果不明，重连按付款和申请号查两张表，核对参数和终态。渠道结果不明只查原渠道号。

以下片段使用验收脚本中已初始化的连接配置和快照。收货事实为合成数据。各段事务独立，实际业务要在收到对应回执后再推进。

```python
from line_allocation import reserve_line
from run_lab import transaction, perform
from zero_return import Receipt, decide_return

with transaction(cfg) as cur:
    pending = reserve_line(cur, 1, b"new", 20, 2, allow_zero=True)
if pending[0] not in ("awaiting_return", "replay") or pending[1] not in ("AWAITING_RETURN", "ACCEPTED"):
    raise RuntimeError("check original request")
receipt = Receipt(1, b"new", 20, 2, b"recv-2", "ACCEPTED")
decision = perform(cfg, decide_return, receipt)
if decision not in ("applied", "duplicate"):
    raise RuntimeError("check original receipt")
last = perform(cfg, reserve_line, 1, b"last", 20, 1)
print(last)  # 新申请有可用额度时为 ("created", "HELD", b"p1-last", 1)
```

### 运行与核账

2026-12-18 在 macOS 26.5 arm64、Docker Desktop 引擎 27.3.1、MySQL Community 8.4.13 InnoDB、CPython 3.13.7 和 PyMySQL 1.1.2 实测。与上文 Linux 8.0.46 的历史记录分开。需要本机 Docker Unix 套接字上下文、未设置 DOCKER_HOST、Python 3 和 pip。在仓库根先确认镜像，缺少时才拉取。

```sh
image=mysql@sha256:2eefa37102820b382a2655dd5f0d3c237dc9e7101881cf8606f0552b134676ac
docker image inspect "$image" >/dev/null || docker pull "$image"
sh labs/mysql-partial-refund-budget/verify-zero.sh
```

[脚本](verify-zero.sh)临时安装[驱动](../mysql-commission-settlement/requirements.txt)。[验收程序](verify_zero.py)用已存在的镜像启动隔离网络、内存数据目录和回环随机端口，验证临时 CA 下的 TLS。退出清理容器和网络，保留镜像。先运行原付款预算、按件分摊和[派发恢复](dispatch_recovery.py)用例，再用新库验证退件。用两条独立连接在 `performance_schema.data_lock_waits` 观察到付款主键争锁。脚本在清理前换连接执行以下 SQL，最后两列均应为 0。

```sql
SELECT z.payment_id,z.line_id,z.request_key,z.quantity,z.state,
       COUNT(r.request_key) AS cash_rows,COUNT(d.request_key) AS tasks
FROM zero_cash_return z
LEFT JOIN refund_request r USING(payment_id,request_key)
LEFT JOIN refund_dispatch d USING(payment_id,request_key)
GROUP BY z.payment_id,z.line_id,z.request_key,z.quantity,z.state
ORDER BY z.payment_id,z.request_key;
```

```text
PASS refused=0 units, original receipt replay and mismatches leave new return pending
PASS rollback then competing decisions: accepted=2 once, held=999, zero cash tasks=0
PASS unknown 999+1 blocks last cent; no orphan claim; prior rejection releases 1
python -O settlement returned applied
observer last (1, 'SUCCEEDED', b'p1-last') held/refunded (999, 1)
PASS last unit=1 cent; other unknown=999; both settled=1000; extra unit/cent refused
PASS cash/return/cash=1/0/1; concurrent dispatch blocked; cross-payment receipt refused
PASS audit ((1, 20, b'new', 2, 'ACCEPTED', 0, 0), (1, 20, b'old', 2, 'REFUSED', 0, 0), (2, 20, b'fourth', 1, 'ACCEPTED', 0, 0))
```

- 验收事务中途回滚，外部仍见待验。重新验收与拒收争锁，先提交验收后仅记两件。拒收旧单回执不能结清新申请。另一笔付款五件共 2 分，按三件、一件、一件依次退 1、0、1 分，同号现金派发被挡住。
- 甲行验收时只有乙行的 999 分未决。再加一笔单独的 1 分未决，末件被原付款预算拒绝，没有残留行申请。该笔 1 分明确失败后末件才可冻结。乙行最后确认成功，总计正好 1000 分。
- 修复前在 `python -O` 子进程中，末件结算返回 `applied`，另一连接仍读到 `HELD`，占用/已退为 1000/0。原代码把更新 SQL 写在断言中。现在正常执行 SQL 并显式检查更新行数，独立连接读到 999/1，重复确认不多记。验收主进程始终开启断言。

仅验证单库、本地金额与合成终态。不含真实支付、仓储签名、自动调度、退券、掉电恢复或跨库原子性。参考 [InnoDB 锁定读与示例](https://dev.mysql.com/doc/refman/8.4/en/innodb-locking-reads.html)、[锁等待观测](https://dev.mysql.com/doc/refman/8.4/en/performance-schema-data-lock-waits-table.html)、[唯一索引与空值](https://dev.mysql.com/doc/refman/8.4/en/create-index.html)和 [Python 断言与优化模式](https://docs.python.org/3.13/reference/simple_stmts.html#the-assert-statement)。

<a id="dispatch-recovery"></a>
## 退款 Worker 停了：额度留下，用原单号继续查

**解决什么业务问题？** 售后申请已占用 ¥60，发送任务可能在调用渠道前或之后退出，另一个 Worker 无法区分“未发送”和“已发送但没拿到结果”。不能换一个退款号重发，也不能把 ¥60 提前放回预算。

**建议怎么使用？** 让待办与退款占额同事务写入。首领用短事务先保存“可能已发送”，提交后才允许出库调用一次原号；此后接管只拿原号查单。任务租约和递增代数用于拒绝旧 Worker 回写；终态证据入账与任务完成同事务。

1. 已有付款锁及退款台账时增加 [任务表](dispatch-schema.sql)，每个付款和申请键只有一个任务。申请入口依然按付款预算扣除成功退款和未知占额；重复申请回原号。
2. 在 [Worker 周期](dispatch_recovery.py) 里先锁付款，再锁任务，锁后另取数据库 UTC 时间。首次领取在事务提交前把任务改接管查单、退款改未知，然后在事务外处理渠道。任意后续领取只按同一渠道退款号查单。出现不明结果应做退避或人工核查；示例为了验证只释放租约，不实现调度或退避。
3. 接入适配器前必须确定渠道支持的查单接口、可见性和终态语义。**查不到、超时、金额不一致都不是最终退款失败。** 这里只接受上游已验真且交易、退款号、币种、金额均匹配的终态。成功「占额变已退」，确认为拒绝才释放。回写还要校验本次领取代数和租约；数据库租约不撤销旧 Worker 已发出的请求，不能替代渠道自己的幂等或定向人工处理。
4. 如果首领在真正请求前退出，也可能一直查不到。保守做法仍保留占额并转查单/人工处理；只有渠道合同明确安全重复使用原号、可证明最终不可能发生扣款，或有取得的权威终态时，才制定额外恢复策略。本例不自动补发，不执行实际退款。

```sh
sh labs/mysql-partial-refund-budget/verify.sh --dispatch-recovery
```

非 root Linux x86_64 / Python 3、curl、dpkg-deb、sha256sum；沿用本例固定包，退出清理测试实例。2026-12-11 实测 MySQL 8.0.46 / InnoDB 回环 TCP/TLS，CPython 3.12.16 / PyMySQL 1.1.2：

| 注入条件 | 核对结果 |
| --- | --- |
| 占额与任务在提交前回滚 | 占额 ¥0，无可领取任务 |
| 首次领取事务提交，无结果写回 | 原号 `p1-A`；租约内忙，过期后新代数只查原号；旧代数证据写入拒绝 |
| 新代数遇金额不匹配、或查单未知 | ¥60 仍占用，¥40 申请仍差一分，不能创建 |
| 同号匹配成功，重复送达 | 记成功 ¥60 一次，余 ¥39.99 可以申请；独立的终态拒绝释放 ¥60 一次 |

只实测 MySQL 台账、数据库租约及合成证据，从多个独立连接模拟写回中断，不启动外部 Worker，也未模拟信号杀进程、HTTP、退款渠道、到账、跨库、扫描调度、退避或者吞吐。方案来源：[InnoDB 锁定读](https://dev.mysql.com/doc/refman/8.0/en/innodb-locking-reads.html) · [MySQL 当前时刻函数](https://dev.mysql.com/doc/refman/8.0/en/date-and-time-functions.html) · [MySQL 8.0.46 源码](https://github.com/mysql/mysql-server/tree/mysql-8.0.46)。

<a id="dispatch-http"></a>
### HTTP 回包丢了：渠道收到了，查单一开始却没找到

接续上面的台账状态机，替换直接构造本地证据的步骤，使用 [Python 本地 HTTP 例程](dispatch_http.py)。MySQL 保存退款预算、原号及领取代数；HTTP 客户端用原号请求/查单；合成渠道在收到原号后记录请求，故意断开连接，不发响应。三个模块都运行在回环地址；HTTP 端点和响应完全是实验定义，不是第三方 API。

```sh
sh labs/mysql-partial-refund-budget/verify.sh --dispatch-http
```

依赖同上一节；HTTP 使用 CPython 3.12.16 标准库，无额外服务包。实际核对 MySQL 8.0.46 和 HTTP 观察结果：

| 回环观察 | 数据库行为 |
| --- | --- |
| 合成渠道已登记 ¥60，客户端收到 `RemoteDisconnected` | 按原号保持未知，不再做第二次 POST |
| 接管首次 GET 得 404，第二次 HTTP 200 金额却为 ¥59.99 | ¥60 仍占预算，¥40 申请差一分钱；HTTP 码不是业务终态 |
| 第三次 GET 同号同金额证据匹配 | 仅新领取代数可入账 ¥60 一次，余 ¥39.99 可申请 |

最终核对 **一次 POST、三次原号 GET**，没有新退款号或再次创建。2026-12-11 在托管 Linux x86_64、MySQL 8.0.46 回环 TLS 与 CPython 3.12.16 回环 HTTP 联调。接入现有支付适配器时应保留可审计的原号，将网络断连和暂不可见先归入不明；只有在验真及规则确认后才把 HTTP 响应转成台账终态。真实渠道的验签、HTTP 错误分类、重复原号政策、查单时效、入账、强停和调度退避均未验证。参见 [CPython HTTP 客户端](https://docs.python.org/3.12/library/http.client.html#http.client.RemoteDisconnected)。

<a id="dispatch-retry"></a>

## 退款查不到，怎样隔一会儿再查，查满也不释放额度？

**解决什么问题？** ¥99.99 的原付款有 ¥60 退款结果未知。每轮都查会反复打渠道；把查满三次当成退款失败，放掉 ¥60 后另一笔 ¥40.00 可能被接纳，后续原退款成功就超实付。

**建议怎么用？** 在 MySQL 事实台账旁记录下一次查询时间、已发放的查询资格次数和转人工时刻。扫描不改变业务状态，只给候选。由原付款锁下的短事务重新检查是否到了时间、是否还有有效租约、是否允许自动查；只有同一退款号、同一领取代数及匹配的权威终态，才能完成台账。

1. 上游申请照常按原付款预占。首次领取时先明确「可能已发送」，随后才能调用。以后的领取只能得到原渠道退款 ID 的**查单**资格，不能换号重发。
2. 自动扫描可分别取首次发送和待查询队列的限量候选。Worker 事务内再次判断候选，有租约则跳过，未到期也跳过。查询资格的计数和最早下次查询时间在领取时一起落库；即使进程领取后退出、没来得及记录响应，也不会马上轮询，更不会无限领取。查询在数据库事务之外。
3. 收到暂时没结果的响应，保留 UNKNOWN 与预占，撤销本次租约，按退避安排下次；遇到金额、币种或身份等不符，立即转对账。样例在首次发送未决后等 30 秒，下一次未决等 60 秒，再下一次等 120 秒，最多发放三次自动查询资格。真实间隔、上限、并发和总期限按渠道可见性与服务要求选择；领取次数不是渠道实际收到的请求数。
4. 查满仍不明则退出自动扫描，记录待人工。授权的对账路径可以按原号重新领查单资格，不反复放回自动队列。只有退款号、原交易号、币种、分值和状态都匹配且由渠道适配器验真的终态才变更业务账：成功从预占转实退，明确最终拒绝才还额度。人工入口鉴权、审计证据及告警需接入现有系统，不能对外开放测试入口。

```sh
sh labs/mysql-partial-refund-budget/verify.sh --dispatch-retry
```

[扫描、领取、退避与终态验证](dispatch_retry.py) · [MySQL 字段](retry-schema.sql) · [原领取逻辑](dispatch_recovery.py)。

| 核对场景 | 实测结果 |
| --- | --- |
| 退避及自动查满 | 测试时钟上 t31 / t92 / t213 才可领查单。早 1 秒被拒；已有有效租约或旧领取代数不再改账。第三次没结果转人工，¥60 仍占，申请 ¥40.00 拒绝；另一原付款正常结束。 |
| 领取后完全没回写 | 自动查询资格在 t30 / t90 / t210 发放，最后一份租约到 t220 才转人工，未加发第四次也未释放。 |
| 人工按原号再核对 | 少 1 分的成功不记账；真正匹配的 ¥60.00 只记一次，之后仍可申请 ¥39.99。另一条测试按匹配的终态拒绝才释放。 |

2026-12-12 北京时间 04:00 轮，OpenAI 托管 Debian 13 x86_64、Python 3.12.16、MySQL Community 8.0.46、InnoDB/TLS、PyMySQL 1.1.2。测试使用可控时间、合成渠道证据和手动驱动的真实 SQL 扫描/领取事务；实际路径用取锁后的 `UTC_TIMESTAMP(6)`。不等同于真实调度器、HTTP 重试或外部退款验证；[此前回环 HTTP](#dispatch-http)是独立验证。未验多实例吞吐、公平性、强停进程、人工工单、渠道调用限流或到账。

官方资料：[InnoDB 锁定读取](https://dev.mysql.com/doc/refman/8.0/en/innodb-locking-reads.html) · [MySQL UTC_TIMESTAMP](https://dev.mysql.com/doc/refman/8.0/en/date-and-time-functions.html#function_utc-timestamp)。

<a id="dispatch-alipay"></a>

## 支付宝第二笔部分退款：验签查单结果怎样接到 MySQL

**解决什么问题？** 一笔 ¥99.99 已退 ¥60.00，再退 ¥39.99。同步响应显示累计退款 ¥99.99；它既不能当成这次的 ¥39.99，也不能因为金额不同就释放这笔占额。

**怎么用？** [MySQL 台账](schema.sql)按实付占额；先提交并绑定原订单号、原交易号和退款号，再由 [EasySDK Java 适配器](../alipay-easysdk-partial-refund/Verify.java)在事务外按原号退款、查单。第一次能发送，后续只查原号。同步累计额不进入单笔账。只有验签通过且原商户订单、渠道交易、原退款号、单笔金额与成功状态全部匹配，才把单笔证据交给 [短事务](dispatch_recovery.py)，并核对领取代数。网络和 SDK 失败不等于明确拒绝；本例只确认成功，不定义业务上的最终失败映射。

```sh
sh labs/mysql-partial-refund-budget/verify.sh --dispatch-alipay
```

需要 Linux x86_64 非 root、Python 3.12、JDK 21、`curl`、`sha256sum`、`dpkg-deb`。脚本临时安装固定版本 MySQL、PyMySQL 和 [SHA-256 校验的 SDK 依赖](../alipay-easysdk-app-timeout/artifacts.txt)。Java 在回环上签名发请求、用真实 EasySDK 验证回包；[测试桥](dispatch_alipay.py)从已占额记录取原引用和应退分值，按真实调用结果推进 MySQL。桥仅用于演示，不暴露对外业务 API。真实服务还须按原捕获记录绑定商户、配置和币别；这里固定 CNY，查单回包没有独立币别校验。

| 核对点 | 2026-12-13 北京时间实测 |
| --- | --- |
| 第一次已确认 ¥60.00；第二笔发送 ¥39.99、回包累计 ¥99.99 | MySQL 确认 6000 分、继续占用 3999 分；累计额不直接落单笔账 |
| 同原号查单：坏签名、回成第一笔、单笔 3998 分 | 一律不放行或扣减占额；再申请 1 分仍被拒绝 |
| 正确验签及同号 3999 分 | 旧领用代数拒写，当前代确认，重放不变；最终 2 条成功记录（6000＋3999 分），占额 0 |
| 出网次数 | 本地桩检查 1 次退款、4 次原号查询，所有请求均核验 RSA2；第一笔是测试前提，不含实际 SDK 流量 |

实测 OpenAI 托管 Debian 13 x86_64、OpenJDK 21.0.13.1、EasySDK 2.2.3 / Kernel 1.0.12、MySQL 8.0.46（回环 TLS）、CPython 3.12.16 / PyMySQL 1.1.2。只访问本机合成网关，没有真实支付宝网关、商户权限、到账、真实状态延迟、网络故障恢复或调度集群联调。断连和查询尚未可见另见 [通用 HTTP 实验](#dispatch-http)，不把它当成支付宝线上响应约定。官方参考见 [EasySDK 单组件教程](../alipay-easysdk-partial-refund/README.md)。

<a id="dispatch-crash"></a>

## 退款发送进程被强停：不知道首笔有没有发出去

**解决什么问题？** Worker 第一次提交领取后就被杀掉，可能还没发请求，也可能渠道已经收到了。看同一个 MySQL 未决状态无法区分，不能补发新号或退回预占。

**怎么用？** 售后接口先按原付款把申请、额度与任务一起落库；Worker 领取首发权时先在短事务提交 `UNKNOWN`、租约和领取代号，再在事务外调退款接口。接管 Worker 租约到期只用原退款号查询；适配器负责验真和字段核对，台账事务只接收当前代、本付款、本退款号、同币种和同金额的权威终态。查不到要保留原占用，设退避或转人工，不要依赖进程内「请求发了吗」的标志。具备渠道书面确认的原号幂等与重试合同时，才可另行设计重发路径；这轮未验证。

复用 [现有表结构和领取/完成逻辑](dispatch_recovery.py)，[测试程序](dispatch_crash.py) 使用独立 Python 发送进程、真实 MySQL 和合成回环 HTTP 网关。无需 Docker、真实渠道或密钥；Linux x86_64、非 root、Python 3.12（含 pip）、curl、dpkg-deb，初始化依赖见 [MySQL 安装和校验脚本](../mysql-commission-settlement/mysql-env.sh)。

```sh
sh labs/mysql-partial-refund-budget/verify.sh --dispatch-crash
```

| 真正发送 SIGKILL 的时点 | HTTP 请求计数与核对 | 独立 MySQL 连接看到的结果 |
| --- | --- | --- |
| 模拟网关已记录请求，但未给 Worker 回包 | 仅 1 次 POST；沿原号 `p1-A` 查得 6000 分终态 | 停止后先占 6000 分；旧代回写被拒，当前代成功只记一次 6000 分，另一个申请可占 3999 分 |
| 首次领取已提交，但还未发 HTTP | 0 次 POST；沿原号 `p2-A` 查得 HTTP 404 | 停止前后无首发回执，未决继续占 6000 分，4000 分申请拒绝；下一代仍只能查原号 |

2026-12-14 在 OpenAI 托管 Debian Linux x86_64、CPython 3.12.16、PyMySQL 1.1.2、MySQL 8.0.46/InnoDB（回环 TLS）实测。两个子进程均以 `-SIGKILL` 结束，网关进程未停，接管由测试驱动；网关记录只在内存中。未验证真实渠道幂等合同、验签、退款到账、自动调度、网关或数据库崩溃。MySQL 锁保证本地一致性，不保证远端收到或仅执行一次。[MySQL 锁读](https://dev.mysql.com/doc/refman/8.0/en/innodb-locking-reads.html) · [Python 进程终止](https://docs.python.org/3.12/library/multiprocessing.html#multiprocessing.Process.kill)

<a id="paid-coupon-return"></a>

## 订单实付已全部退回，但商品没退齐，券能恢复吗？

**仅当结算时约定「全部商品退回并全退实付才返原券」时，两项都确认才恢复。** 正金额已退完，不代表零元赠品或行实付为零的商品已经退回。仓库先确认也不能代替到账；仅退款、部分退件或未知结果不解锁。若业务规则为付款后永不退券，冻结 `NEVER` 即可，无需解锁。未付款超时仍走[未付原占用退券](../../docs/scenarios/order-unpaid-timeout.md#timeout-coupon-return)。

1. 在建单/付款快照里保存原付款、实付分值、原已发券 ID 及占用代次、返券规则。此例只支持单笔正额实付、同库和一张原券。以 [独立建表](coupon-return.sql) 试跑，不直接迁移生产表。
2. 支付侧只把权威成功的原付款、原退款号及**单笔**实际退分输入 [`reconcile`](coupon_return.py)；未决和撤回要留在退款流程，不传入此模块。仓储侧先核对每条原订单行、数量及零分行，再提供不可变的整单验收凭证。示例接受合成凭证，未连接支付/仓储，也不生成验收凭证。
3. 两路按原订单主键串行写证据，最后一个条件满足才锁原券、核对持有订单和代次，在同一事务更新返券凭证。旧券截止时间原样保留；已过期只记 `EXPIRED`，不再可用。新订单使用券还需自行锁券、验证当前归属和时效。旧退款事件重放只读取原回执，不碰新订单的券。
4. 操作结果未知按原号重试；同号异量、整单凭证冲突或原券代次不符不自动纠正。生产接入应持久保留支付与仓储原记录用于查对和补跑，并避免旁路写入；权威退款已成功不会因本地返券失败而撤销。不要把退款通知的 ACK 当作业务落库完成。

**运行**：Linux x86_64 非 root、Python 3/pip、curl、dpkg-deb、sha256sum；脚本校验并使用隔离 MySQL 8.0.46 和 PyMySQL 1.1.2。

```sh
sh labs/mysql-partial-refund-budget/verify-coupon-return.sh
```

**2026-12-17 云端实测**：Debian 13.7 x86_64、Python 3.12.16。实退 60＋40 分但缺全件验收时，券仍为 `USED`。补齐才变 `READY`；中途失败回滚，原凭证重试成功；后来新订单持券，旧退款重投未改变新占用。异量、串付款和多退一分不通过。反向到达也可完成，但已过期仍为 `EXPIRED`、不返券政策继续 `USED`。两个独立连接的末笔退款真正在原订单主键争锁，提交后重试方只回放，最终仅两条退款证据。见[运行断言](verify_coupon_return.py)。未验证真实退货、支付、优惠条款或跨库传递；原订单金额为零、多笔付款、拆分预付与更正凭证须另定义。

官方资料：[MySQL 锁定读](https://dev.mysql.com/doc/refman/8.0/en/innodb-locking-reads.html) · [CHECK 约束](https://dev.mysql.com/doc/refman/8.0/en/create-table-check-constraints.html)。
