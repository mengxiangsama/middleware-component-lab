# Go decimal 分摊整单优惠并处理分币尾差

一张订单有三条各 10.00 元的明细，整单优惠 1.00 元。每条明细分别四舍五入是 0.33 元，合计 0.99 元。订单服务可以先按明细金额比例分配，再补齐剩余的分币，保证商品行优惠合计等于整单优惠。对账或按行退款时，可以使用结算时记录的分摊金额。

| 组件 | 在项目中的用法 |
| --- | --- |
| 订单服务 | 传入商品行 ID、行金额和整单优惠，使用相同的行 ID 重算同一组输入。 |
| Go `shopspring/decimal` | 从十进制金额文本构造定点数，用 `QuoRem` 计算保留两位的商与剩余值，按 0.01 元补齐尾差。 |
| 退款或对账服务 | 用订单确认时保存的商品行优惠计算实际支付金额。 |

## 接入步骤

1. 调用 [AllocateDiscount](discount.go)，传入唯一、稳定的商品行 ID。金额和整单优惠用非负十进制文本，最多两位小数。折扣上限为订单明细小计，可覆盖等于小计的整单减免。
2. 计算每行金额乘以整单优惠，再除以订单小计。用 `QuoRem(小计, 2)` 拿到精确到分的初始金额和余数。同一订单的分母相同，可以直接比较余数。
3. 将尚未分配的分币按余数从大到小补给各行。余数相同，按行 ID 的字符串顺序补分并返回。数字行号与两层优惠见[报价和下单差一分](#numeric-line-ties)。
4. 核对所有明细的优惠合计等于整单优惠。每行的实际支付金额可以用 `Gross.Sub(Discount)` 计算，输出金额时用 `StringFixed(2)`。

## 运行与验证

需要 Go 1.24 或更高版本。示例固定使用 `shopspring/decimal v1.6.0`。从仓库根目录执行测试。

```sh
go -C labs/go-decimal-invoice-discount test -count=1 -v
```

| 待分摊优惠 | 实测商品行优惠 | 检查点 |
| --- | --- | --- |
| 1.00 | 0.34、0.33、0.33 | 三个等额商品行中，最小 ID 获得尾差的一分。 |
| 2.53 | 2.02、0.51、0.00 | 金额为 19.99、4.99、0.00 的商品行按余数分配，零金额行仍为零。 |
| 11.99 | 2.01、9.98 | 整单减免时，每条优惠等于各自行金额。 |
| 0.00 | 0.00 | 零金额订单得到零优惠。 |

测试反转商品行输入顺序，复核每行金额和合计相同。超过小计、超过两位小数的金额、负金额、空账单和重复行 ID 都返回校验错误。测试还验证三条明细单独舍入得到的优惠合计为 0.99。

<a id="numeric-line-ties"></a>

## 预览和下单总额一样，为什么单退第 2 行会差一分？

**问题出在并列时给谁补一分。** [单层接口](discount.go)按字符串比较，`"10"` 排在 `"2"` 前面。[MySQL 定稿](../mysql-order-discount-allocation/allocation.sql)用有符号 BIGINT 排，2 在 10 前面。两种顺序各有适用条件。把文本规则直接用到数字行号的订单上，即使两边都分完了所有优惠，也可能把钱分到不同行。

**建议按结算链路选择。** 只有一种优惠、行号本来就是文本时，可以保留上面的接口和字符串顺序。报价和下单都在同库时，可以共用 [MySQL 两层分摊](../mysql-order-discount-allocation/README.md)，减少两份实现长期偏离的风险。已有 Go 报价服务且需要在内存里试算时，用 [AllocateStacked](stacked.go) 预览，在发布规则前用下方命令和 MySQL 做逐行比对。定稿只认订单事务保存的原行。见[限品券场景](../../docs/scenarios/coupon-scoped-threshold.md#numeric-line-ties)。

### 接到报价服务

券资格、门槛、能否叠加和优惠总额由服务端先算好。下面是同包调用片段，金额单位为分，`Gross` 是整行原价，`Eligible` 是该行是否参与限品券分摊。

```go
rows, err := AllocateStacked([]OrderLine{
    {ID: "10", Gross: 51, Eligible: true},
    {ID: "11", Gross: 98},
    {ID: "2", Gross: 51, Eligible: true},
}, 1, 1)
```

1. 出错就中止本次报价。要求非空订单、非负整数分、合计最多 10 亿分。行号须为唯一的 1 至 9223372036854775807 的十进制文本，拒绝前导零、符号、空白和重复值。通过 JSON 传行号时保留字符串，避免大整数先被转成浮点数。原 SQL 表允许非正行号，接入层也要执行上述约束。
2. Go 内部把行号左补零到 19 位，复用两次 `AllocateDiscount`。先按可用券的各行原价分券，再按**所有行的券后余额**分满减。每层都按余数降序、同余按数字行号升序补分，超出该层基数的预算直接拒绝。返回原行号和两种优惠，按数字行号排序。例中 `rows[0]` 为行 2，原价 51、券 1、满减 0、应付 50 分。
3. 预览无写入。提交时锁报价主行，复核版本、原行和预算，所有改价路径须遵守相同锁协议。若复算与用户确认的逐行结果不同，停止提交并重新确认。示例中的 [freeze](../mysql-order-discount-allocation/verify_allocation.py) 同事务保存原行和定稿标记，失败回滚。提交回执不明时按原订单号查定稿，已冻结就读原结果。不能因报价算法更新覆盖历史订单。跨服务版本校验和重新确认流程需自行接入。

### 复现与核对

Go 模块要求 Go 1.24+，固定 decimal v1.6.0。第一条只跑 Go。第二条还需非 root 环境、Python 3、pip 和 [MySQL 实例脚本依赖](../mysql-order-discount-allocation/README.md)，会编译[夹具程序](cmd/verifyshares/main.go)并启动回环地址上的临时 MySQL。从仓库根执行。

```sh
go -C labs/go-decimal-invoice-discount test -count=1 -v ./...
sh labs/mysql-order-discount-allocation/verify.sh --go
```

[Go 对照测试](stacked_test.go)中，依次看行 2、10、11，原价 51、51、98 分。前两行用券，共分 1 分券。表中三元组均按该行号顺序列出。

| 满减 | 同余时的行号顺序 | 各行券额 | 各行满减 | 各行应付 | 合计应付 |
| ---: | --- | --- | --- | --- | ---: |
| 1 | 文本 | 0/1/0 | 0/0/1 | 51/50/97 | 198 |
| 1 | 数字 | 1/0/0 | 0/0/1 | 50/51/97 | 198 |
| 2 | 文本 | 0/1/0 | 1/0/1 | 50/50/97 | 197 |
| 2 | 数字 | 1/0/0 | 0/1/1 | 50/50/97 | 197 |

满减 2 分时，每行应付都相同，券与满减却互换了归属。只核对应付会漏掉这类错误。[联调脚本](../mysql-order-discount-allocation/verify_go.py)把同一批合成报价分别交给 Go 程序和 MySQL，读取定稿表，逐行比较行号、原分、券、满减、应付。输出应包含以下三行。

```text
promo=1 (id,gross,coupon,promo,due)=(('2', 51, 1, 0, 50), ('10', 51, 0, 0, 51), ('11', 98, 0, 1, 97))
promo=2 (id,gross,coupon,promo,due)=(('2', 51, 1, 0, 50), ('10', 51, 0, 1, 50), ('11', 98, 0, 1, 97))
Go vs MySQL: 37 matched including replay and reversed preview, 5 rejected on both sides with no snapshot
```

2026-12-22 在 macOS 26.5 arm64、Go 1.24.2、shopspring/decimal v1.6.0、CPython 3.13.7、PyMySQL 1.1.2、MySQL 8.0.46 InnoDB/TLS 实测。7 组固定样本覆盖两层并列、零基数、全免、相邻大行号及金额上限，另有固定种子生成的 30 组。Go 反序输入、MySQL 首次定稿与重放结果一致。无适用行却用券、满减超额、负券额、原价合计超限、空单均被双方拒绝且没有定稿行。格式异常行号由 Go 单测覆盖。

这是两端对同一批报价的比对。未部署报价服务，未测并发压测或跨库事务。`Due` 和表中 `paid` 都表示应付。实收需要[独立账目](../../docs/scenarios/order-price-reconciliation.md#discount-audit)，按件退款、预占和渠道恢复另见[部分退款](../../docs/scenarios/partial-refund-budget.md)。

参考 [Go 字符串比较](https://go.dev/ref/spec#Comparison_operators)、[decimal v1.6.0 源码](https://github.com/shopspring/decimal/blob/v1.6.0/decimal.go)、[MySQL 整数范围](https://dev.mysql.com/doc/refman/8.0/en/integer-types.html)和[锁定读](https://dev.mysql.com/doc/refman/8.0/en/innodb-locking-reads.html)。

## 官方资料

- [shopspring/decimal v1.6.0 发布说明](https://github.com/shopspring/decimal/releases/tag/v1.6.0)
- [shopspring/decimal QuoRem API](https://pkg.go.dev/github.com/shopspring/decimal#Decimal.QuoRem)
- [shopspring/decimal 金额文本用法](https://github.com/shopspring/decimal/blob/v1.6.0/README.md)

<a id="overlapping-coupons"></a>
## 限品券范围重叠，第二张还能不能用？

[限品券报价](../../docs/scenarios/coupon-scoped-threshold.md#overlapping-coupons)先按服务端批准的用券顺序试算。仅适用于逐券判断剩余门槛、每张全额使用的合同。若按原价判断、券不能叠加或要求搜索最优顺序，需要另定规则。

1. 结算服务冻结商品行、券顺序、券号和适用行，金额统一用整数分。调用 [AllocateCoupons](coupons.go)，输入 BasketLine 列表和有序的 ScopedCoupon 列表。沿用本例正整数行号与十亿分整单上限。
2. 每张券只看自己范围内的余额，过门槛且足够抵扣才调用 [AllocateStacked](stacked.go) 分摊，整单满减传 0。每一步 Gross 是期初余额，Due 是下一步的基数。保存逐券逐行明细，最终应付只取最后一步。
3. 任一张不满足时返回错误和空结果，不保留第一张的部分报价。同一输入可重算，商品顺序不影响分币。建单仍需按同一版本复核、用稳定请求号防重，在事务内统一核销或回滚。响应未知时先查原单。此试算本身不写库。单机建单见[多券核销](#coupon-atomic)，退款与补偿未验。

[两张券用例](coupons_test.go)中，行 2 和 10 各 100 分，行 11 的 900 分不参与。A 满 200 减 51，按数字行号分到 26 和 25。B 只适用行 10，满 75 减 20 恰好通过。若先扣 B，A 只剩 180 分可计。把 B 门槛改成 76 也不能靠行 11 凑足。

2026-12-26，macOS 26.5 arm64、Go 1.24.2、shopspring/decimal v1.6.0。仓库根执行以下命令，两次通过，另验重复券号、越额、重复及未知行、零面额和原单券回归。

```sh
(cd labs/go-decimal-invoice-discount && go test -count=1 -v ./...)
```

```text
A=26+25 B base=75 due=74/55/900; minimum 76 and reversed coupon order rejected
```

[QuoRem 源码](https://raw.githubusercontent.com/shopspring/decimal/v1.6.0/decimal.go) · [上游断言](https://raw.githubusercontent.com/shopspring/decimal/v1.6.0/decimal_test.go) · [金额示例](https://raw.githubusercontent.com/shopspring/decimal/v1.6.0/README.md)

<a id="coupon-atomic"></a>
## 一单用两张券，第二张被抢走怎么办？

[单机多券建单](../../docs/scenarios/coupon-scoped-threshold.md#coupon-atomic)要求整组券一起生效。适合可串行写入、同一 SQLite 文件管理报价和券的小店。仅展示优惠用前面的试算即可。

1. 用 [Go 示例](cmd/quoteexample/main.go)生成 AB 与 CB 两个报价，均使用第二张券 B。服务端把已批准的分摊按用户和唯一报价号冻结，内容不可覆盖。只取最后一步应付 74、55、900 分求和。演示用受控 JSON 导入，不能接受客户端自报金额。
2. 使用 [redeem.py](redeem.py) 的 DDL，开启外键。给 checkout 传[符合事务要求的空闲 sqlite3 连接](#checkout-mode)、已认证用户、稳定订单号与报价号。先查原订单，已有订单只接受原用户和原报价。新订单在 BEGIN IMMEDIATE 内读取有效报价、保存应付与全部分摊、停用报价，再按归属和未用条件逐券更新。
3. 写锁忙时限次退避并重试整笔。券冲突则退出事务，重新选券报价，避免手工释放已回滚的券。报价标记恢复不代表券仍可用。提交结果未知时用[原号重查整单](#checkout-interruption)。已提交后的未付取消见[整批退券](#return-pair)。

仓库根执行，需 Go 1.24+、shopspring/decimal v1.6.0、Python 3.11+ 和 SQLite 3.37+。

```sh
(cd labs/go-decimal-invoice-discount && go test -count=1 ./... && go run ./cmd/quoteexample | python3 -B verify_redeem.py)
```

2026-12-26，macOS 26.5 arm64、Go 1.24.2、Python 3.13.7、SQLite 3.50.4。两次将实际 Go 输出交给[双连接测试](verify_redeem.py)，均得到以下结果。

```text
SQLITE_BUSY -> C rolled back on B conflict; AB=1029 replay=1029 orders=1
```

测试触发器在 A 写入后让另一连接争锁。AB 提交后重试 CB，观察到 C 被暂时写入，B 冲突后重开文件核对 C 未用，只有 AB 一单，分摊与 Go 原文一致。原号换报价、新号重复用 AB 均被拒。未验真实鉴权、报价动态过期、进程崩溃、支付和跨库事务。

[写事务](https://www.sqlite.org/lang_transaction.html) · [SQLite 锁测试](https://raw.githubusercontent.com/sqlite/sqlite/version-3.50.4/test/lock.test) · [decimal 源码](https://raw.githubusercontent.com/shopspring/decimal/v1.6.0/decimal.go)

<a id="checkout-mode"></a>
## 双券建单返回了 1029 分，为什么重开后没有订单？

[限品券建单](../../docs/scenarios/coupon-scoped-threshold.md#checkout-mode)在 [checkout](redeem.py) 内用 BEGIN IMMEDIATE 争取写锁，靠连接上下文退出时提交或回滚。Python 3.12 起，autocommit=True 下该上下文不会提交，即使 isolation_level 仍有值。旧版实测返回 1029 分，连接仍在事务中，关闭后订单数为零。

在专用连接上开启外键，禁止借用已有事务。Python 3.12+ 推荐显式配置如下，3.11 沿用默认事务模式并去掉 autocommit 参数。

~~~python
from contextlib import closing
import sqlite3

with closing(sqlite3.connect(path, autocommit=sqlite3.LEGACY_TRANSACTION_CONTROL)) as db:
    db.execute("PRAGMA foreign_keys=ON")
    due = checkout(db, owner, order, quote)
~~~

本例不支持 isolation_level=None，也不支持由驱动持续开启事务的 autocommit=False。配置错误应换连接，不能在调用方的事务中强行切换模式。争锁或第二张券不可用时按[整单回滚流程](#coupon-atomic)处理。

按上节依赖在仓库根执行，新增连接模式测试需要 Python 3.12+，3.11 会跳过该项。

~~~sh
(cd labs/go-decimal-invoice-discount && go test -count=1 ./... && go run ./cmd/quoteexample | python3 -B verify_redeem.py)
~~~

2026-12-28，macOS 26.5 arm64、Go 1.24.2、shopspring/decimal 1.6.0、Python 3.13.7、SQLite 3.50.4。真实 Go 报价传入[文件库测试](verify_redeem.py)，连续三次均输出：

~~~text
autocommit refused before write; retry=1029 replay=1029 orders=1 coupons=2
~~~

错误连接被拒后无事务、无订单，AB 报价仍有效，券占用数为零。换连接沿用原单号，重开再查只保留一单，两券归属同一单。原写锁竞争及第二张券冲突回滚也通过。未测进程强停、跨库核销或外部扣款。

[Python 事务模式](https://raw.githubusercontent.com/python/cpython/v3.13.7/Doc/library/sqlite3.rst) · [CPython 事务测试](https://raw.githubusercontent.com/python/cpython/v3.13.7/Lib/test/test_sqlite3/test_transactions.py)

<a id="checkout-interruption"></a>
## 双券建单中断后，看到订单就算成功吗？

只适用于可信、不可变的 Go 报价及同库核销。重试窗口内保留原报价正文和券归属。按上节命令生成 AB、CB 两份报价并运行[中断测试](verify_redeem.py)。[checkout](redeem.py) 在同一个写事务里重读订单。已存在时先核对用户和报价号，再用 replay_amount 检查原报价已停用、分摊文本一致、末步逐行应付合计和全部占券归属。旧库可另建 coupon(used_by) 索引，减少按订单找券的扫描。

2026-12-30，macOS 26.5 arm64、Go 1.24.2、shopspring/decimal 1.6.0、Python 3.13.7、SQLite 3.50.4。用真实 Go 输出运行两轮，均得到

```text
before exit=71 retry=1029 replay=1029 orders=1 coupons=2
before recovery faults=6 blocked; original replay=1029
after exit=72 retry=1029 replay=1029 orders=1 coupons=2
after recovery faults=6 blocked; original replay=1029
```

- 子进程在 A 券更新触发器内直接退出。重开后无订单、报价有效、两券都未占用。提交后回包前退出则重开已有一单，报价停用、两券归同一单。两种情况都按原号重试，最终只有一单，应付 1029 分。
- 单独在数据库副本中注入少一张券、券主变化、应付被改、订单快照变化、报价重新启用、多一张券。修复前少券仍返回成功，修复后六类全部拒绝且副本未变。异常由测试注入，进程中断本身未造成半单。
- 冲突时隔离订单，核对原始报价与核销流水，再按业务授权修复。已退券的订单需独立状态机。未验断电、整库回档、真实支付或跨库一致性。

[SQLite 原子提交](https://www.sqlite.org/atomiccommit.html) · [限品优惠券场景](../../docs/scenarios/coupon-scoped-threshold.md#checkout-interruption)

<a id="return-pair"></a>
## 两张券一起退，旧关单通知不能影响下一单

适用于同库、原报价不可变且活动允许两券恢复使用的订单。在支付结果处理服务中先核实用户、订单、报价与终态凭证，只有确认不可能再收款才传 CLOSED_UNPAID，已付款传 PAID。仅本地超时不足以退券。示例使用新建数据库，已有库需先增加 [outcome 表并核对历史终态](redeem.py)，不可默认旧单都未付。

1. 调用 `finalize(db, owner, order, quote, evidence, state)`。凭证号全库唯一，重试保持不变。[写事务](https://www.sqlite.org/lang_transaction.html)内先查原凭证，重复返回 replay，矛盾则停下核对，不能让后到消息覆盖既有终态。
2. 首次处理核对整单分摊和实际券归属，再登记结果。仅未付关闭按原订单和券主条件逐张释放。任意一张失败整笔回滚。写锁忙时限次退避，提交结果未知用原凭证重查。新订单另用有效报价。原订单建单重试返回已关闭。
3. 沿用上节 Go 报价命令，运行 [test_final_outcome](verify_redeem.py)。2026-12-30，macOS 26.5 arm64、Go 1.24.2、shopspring/decimal 1.6.0、Python 3.13.7、SQLite 3.50.4，两轮均输出

```text
unknown blocked; B failure rolled back A; busy retry released AB
old closure replay: A free, B+C held by paid order two, active quotes=0
```

第一单 AB 应付 1029 分，B 释放失败后两券仍属第一单且没有终态回执。写锁释放后重试，两券可用。第二单 CB 使用 B 后，重开文件并重放第一单关闭凭证，B、C 仍属第二单，两份报价均失效。两个相反终态的迟到请求均被拒绝。终态为模拟输入，未验证真实渠道竞态、过期券、支付后退款或跨库补偿。返回[限品优惠券](../../docs/scenarios/coupon-scoped-threshold.md#return-pair)。
