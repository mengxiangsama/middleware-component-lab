# 订单成交价和事后查到的报价不一致，怎样核对？

**解决什么业务问题？** 10:00:04 下单时，订单行保存的单价为 1190 分。10:00:07 才收到一条从 10:00:00 起生效的 1290 分修订。第二天复核差了 100 分，如何分清下单时就有差异，还是后来的修订改变了参考价？

**建议怎么使用？** 保留订单行的成交快照。时间来自文本时先[检查日期、偏移和小数位](#raw-clock)。若报价允许迟到，分别按下单时和复核截止时已收到的资料，核对同一订单行。两次都排除下单后才生效的价格。例中的订单当时与可见报价相符，按后来的资料复核差额为 −100 分。差异交给业务核查，不能据此直接改成交记录或退款。

| 已有条件 | 选法与取舍 |
| --- | --- |
| 同仓同款有零售价、会员价，或不同渠道使用不同价目表 | [按原行价目表核价](#price-book)。需要保留原标识，不能从成交金额猜所属价目表。 |
| 满十件后整行换价，新版撤掉批发档 | [先选完整报价版本，再按原行件数核价](#tier-pricing)。依赖整版报价和原始件数，不能用分档增量或退款后的数量代替。 |
| 优惠后金额低于报价，或整单实收正确却怀疑行间错记 | [分开核对单价与商品行入账](#discount-audit)。要有定稿分摊和独立的行级账，只有整单回执时不能判断行间差异。 |
| 渠道分多份交付，收款笔数齐了但不确定文件是否到齐 | [先验分片清单再核账](#receipt-parts)，需要独立封账清单。 |
| 渠道收款文件中支付号 007 或 NA 读入后丢失 | [原样读取支付号再核对归行](#receipt-csv) |
| 报价恢复后复核组合支付 | [分开看单价、实付和渠道差额](#restore-payments)。沿用原成交分摊。 |
| 组合支付，逐行总额正确仍怀疑渠道记错 | [把每笔收款对到原行](#payment-lines)。保留独立分配计划和实际分录，才能查出渠道间相抵。 |
| 供应商撤销先前的作废通知 | [分时点恢复原修订](#reinstate)，保留作废期间的真实选价。 |
| 供应商仅作废一条错误修订，允许恢复之前的有效报价 | [按作废日志回退](#cancel-revision)。要能指明原版本和获知作废的时点。无需改写历史成交价。 |
| 某仓某款收到暂停报价通知，之后可能重新定价 | [按撤价和恢复事件回放](#withdrawal)。需要明确的动作、接收日志和修订顺序。撤价期间不再用旧报价计算差额。 |
| 只有定价，且有逐条报价的生效、接收时间和修订号 | 推荐[按两个时点回放](../../labs/pandas-effective-price-at-order/README.md#receipt-cut)。可以区分晚到修订与原有差异，需要可靠的接收历史和可复现的输入批次。 |
| 纯定价表，按时到达且不追溯，或只核对表内的事后参考价 | 用[按生效时间向后匹配](../../labs/pandas-effective-price-at-order/verify.py)。依赖更少，无法单凭这张表证明下单时知道什么。 |
| 无接收历史或无成交快照 | 缺接收历史时只做有条件的事后比对。快照缺失时保留未知，回查订单原始凭据。当前商品价无法补出历史实收。 |

## 在项目哪里接入

1. 在订单对账批次读取已封存的订单行与报价。先确认比较的是同币种、同税费和折扣口径的单位价格。订单号加行号唯一，单一价目表按仓库加 SKU 匹配。分价时还需加入[原行价目表](#price-book)，其他定价维度需另行隔离。
2. 含撤价的来源必须保留动作列并启用下文的严格检查。调用 [reconcile](../../labs/pandas-effective-price-at-order/reconcile.py)。pandas 先排除复核截止以后才收到的资料，再在对应的报价范围内向后匹配。生效时间优先，同一生效时间取最高可见修订。普通定价从生效起算，恰好 30 秒仍有效，超过 30 秒即过期。晚收不会续期，暂停报价也不会因超过 30 秒而失效。
3. 分别查看 `then_delta`、`audit_delta`，均为成交快照减参考单价。按订单行检查记录数。未知金额留空，真实零价可参与对比。同版同内容重投保留首次接收时点。金额或动作冲突时停止本批，保留原始凭据，核实后用纠正并重新封存的批次复核。并发导入需先封存一致的输入，脚本不负责锁定源库。

<a id="price-book"></a>

## 零售订单误用会员价，为什么少了 200 分却显示相符？

**解决什么业务问题？** 东仓同一 SKU 同时卖给普通顾客和会员。零售报价 1190 分，稍后会员报价 990 分。一笔零售单按 990 分成交。只按仓和 SKU 取最近一次报价会得到 990 分，漏掉 200 分差异。

**建议怎么使用？** 在下单时保存该行实际采用的价目表标识。离线核价按仓、SKU 和价目表一起匹配。这个例子下单时和复核时的差额均为 −200 分，表示成交单价低于该册参考价。差异交给业务核查，不能据此自动补收或退款。

- **只有一个定价范围**时沿用原回放。上游已经可靠分批也可以按册分别跑，但要在合并前检查全批的订单行唯一性。缺历史身份时不能根据今天的会员等级倒推。
- **同批多张价目表**时，订单行、报价和可选的作废表都传非空字符串 `price_book`。在 [reconcile](../../labs/pandas-effective-price-at-order/reconcile.py) 显式传 `require_price_book=True`。任何一表带该列都会启用隔离，显式开关还能拦住所有表一起漏列。参数与[撤价检查](#withdrawal)可同时启用。
- **修订与重投**按各册自己的首次接收时间回放。会员第 2 版被作废时只回退会员报价。上一条是暂停就保持 `WITHDRAWN`，无本册报价则为 `NO_QUOTE`。同册同版冲突、作废目标不明或同一订单行改册重投均停批。固定原始批次，核实冲突后另封一批重跑。
- **用券或多件行**用 [audit_discounted](../../labs/pandas-effective-price-at-order/discount_audit.py) 透传相同开关。价目表只限定参考单价。用原订单号、行号连接 MySQL 定稿应付与独立入账，见[折后行账](#discount-audit)。

在独立 Python 3.13 环境从仓库根运行。第三条另需支持的平台和 MySQL 下载条件，见[联调说明](../../labs/mysql-order-discount-allocation/README.md#price-book)。

```sh
python3 -m pip install -r labs/pandas-effective-price-at-order/requirements.txt
python3 -B labs/pandas-effective-price-at-order/verify_price_book.py
sh labs/mysql-order-discount-allocation/verify.sh --audit
```

2026-12-21，macOS 26.5 arm64、CPython 3.13.7、pandas 2.2.3、NumPy 2.2.6。[离线回放](../../labs/pandas-effective-price-at-order/verify_price_book.py)与[结果核对](../../labs/pandas-effective-price-at-order/README.md#price-book)覆盖相同价格不同接收时点、停报、作废及缺列。[MySQL 8.0.46 联调](../../labs/mysql-order-discount-allocation/verify_discount_audit.py)中，会员行原单价高 2 分，三行入账差额仍全为 0。订单、价目表和入账为合成输入，未验证会员资格来源、跨册兜底、真实收款或自动退款。

<a id="tier-pricing"></a>

## 满十件优惠已撤，十件仍按八毛成交，怎么查是否少收？

**解决什么业务问题？** 新版只留每件一元，旧版曾有十件起每件八毛。按起订量分别取最近一条报价会把已撤的优惠拼回新表。要分清成交当时已有差异，还是后来才收到改价。

**建议怎么使用？** 若约定每行独立、达到门槛后整行同价，在离线批次按原仓、SKU、价目表先选当时可见的整版报价，再按原行件数查档。复核时固定另一接收截止。两次都排除下单之后才生效的价格。两行 6 件、4 件各自按一元。低于最低档时保留未知，不能回借旧档。按整单累计、分段累进、仅有增量变更或退货后重算的合同需另行处理。

| 同一商品，两单都按 80 分卖出 10 件 | 下单时参考单价 | 第 8 秒复核单价 | 核对结果 |
| --- | --- | --- | --- |
| A 在第 4 秒下单，第 8 秒才收到追溯改价 | 80 分 | 100 分 | 当时相符，事后差异不能直接认定少收 |
| B 在第 8 秒下单，改价已收到 | 100 分 | 100 分 | 每件少 20 分，整行差 −200 分，交业务核查 |

[接入与实测输出](../../labs/pandas-effective-price-at-order/README.md#tier-pricing) · [按整版选档](../../labs/pandas-effective-price-at-order/tier_pricing.py) · [可运行示例](../../labs/pandas-effective-price-at-order/verify_tiers.py)。2026-12-23，macOS 26.5 arm64、Python 3.13.7、pandas 2.2.3、NumPy 2.2.6。安装实验目录的 `requirements.txt` 后在仓库根运行 `python3 -B labs/pandas-effective-price-at-order/verify_tiers.py`，核对 `line_delta=-200` 和 `linear comparisons=640`。输入是合成封存批次。同版重排可重跑，档数不符或同版冲突停止，先核实原件再重跑。不自动补扣。未对接真实报价或收款系统。

<a id="discount-audit"></a>

## 用券后实付低于报价，整单也对得上，怎么判断哪一行收错？

分别核对**每件的报价**和**整行的钱**。先确认订单保留了优惠前单价、数量和定稿分摊，还要有独立的商品行入账明细。若只有整单回执，最多核对总额，不能据此判定每行都正确。若只想确定结算时能否用券或怎么算尾差，先看[限品券与整单满减](coupon-scoped-threshold.md)。

1. 在下单事务里用 [MySQL 分摊 SQL](../../labs/mysql-order-discount-allocation/allocation.sql) 固化原行金额、券和整单优惠。对账任务读已定稿原行，核对单价乘数量、行应付和两类优惠合计。草稿、当前目录价和事后修订都不能重写这份依据。
2. 在结算批次封存后调用 [pandas 逐行核对](../../labs/pandas-effective-price-at-order/discount_audit.py)。单价差仍按下单与复核两个时点计算。另按订单号和行号算 `paid_delta`，单位是分，正值表示本行入账多于定稿应付。两件各 49 分，优惠后整行应付 97 分，不能把 97 除以 2 当成原报价。
3. [联调示例](../../labs/mysql-order-discount-allocation/verify_discount_audit.py)用[启动脚本](../../labs/mysql-order-discount-allocation/verify.sh)建隔离实例。在仓库根目录执行 `sh labs/mysql-order-discount-allocation/verify.sh --audit`。缺行、重行或定稿金额不平就停批，补齐来源后重新封存再跑。差异只供对账，人工核实前不自动补收或退款。

2026-12-20，macOS arm64，MySQL 8.0.46 与 pandas 2.2.3 [联调记录、依赖和命令](../../labs/mysql-order-discount-allocation/README.md#discount-audit)。迟到改价仅让前两行复核单价各差 −10 分。独立明细从 50/50/97 变为 49/51/97，两次总额都是 197 分，后一次逐行入账差额是 −1、+1、0 分。合成明细，未接支付渠道。

<a id="full-payment-lines"></a>
## 组合支付两份明细同时漏掉零额行，合计还能对上吗？

可以。两笔收款分给三行，银行卡在第二行分配 0 分。计划和实际同时漏掉该项，连封存数也按缺件导出时，逐笔逐行金额都能对上。

若结算要求每笔都列全本单，财务复核时用 `audit_payments(..., require_all_lines=True)`，按原订单行数逐笔核对覆盖范围。缺件停批查源，重新封存后复核。若仅需列出约定的部分行，保留下方默认模式，另用独立清单确认适用范围。不能将缺记录直接转为零。

2026-12-24 离线实测 pandas 2.2.3、NumPy 2.2.6。按[依赖和输出](../../labs/pandas-effective-price-at-order/README.md#full-payment-lines)准备环境，在仓库根目录运行 `python3 -B labs/pandas-effective-price-at-order/verify_payment_lines.py`。默认模式 5 项合计相符，全行模式拒绝 5/6，恢复明确零额后通过。两单混批分别核出 6 项、1 项。未接真实支付或并发数据库。[实现](../../labs/pandas-effective-price-at-order/payment_lines.py) · [验收](../../labs/pandas-effective-price-at-order/verify_payment_lines.py)

<a id="payment-lines"></a>

## 银行卡和钱包一起付，整单、每笔、每行都对，还能查出记错渠道吗？

**解决什么业务问题？** 商品应付 197 分。卡付 100，钱包付 97。三行应付和入账都为 50、50、97，但前两行各有一分钱记到了另一种支付方式。只查任一方向的合计都会漏掉。

**建议怎么使用？** 若结算时已约定每笔钱应付到哪一行，在财务复核任务里将这份计划和账务系统的实际分录逐笔逐行比较。两份资料须独立保存。核对结果用于查账，不能自动改价、补扣或退款。

| B1，单位为分 | 行 1 | 行 2 | 行 3 | 收款合计 |
| --- | ---: | ---: | ---: | ---: |
| 卡，计划 → 实际 | 30 → 29 | 20 → 21 | 50 → 50 | 100 |
| 钱包，计划 → 实际 | 20 → 21 | 30 → 29 | 47 → 47 | 97 |
| 各行合计，计划 → 实际 | 50 → 50 | 50 → 50 | 97 → 97 | 197 |

- 只有行汇总时用[折后行账](#discount-audit)。缺独立计划时，即使有两张支付成功回执也无法唯一还原应分金额。不要按比例倒推。支付事件去重见[支付回调](payment-notify-idempotency.md)，售后占额见[部分退款](partial-refund-budget.md)。
- 已有同批封存文件时，按[输入与核对方法](../../labs/pandas-effective-price-at-order/README.md#payment-lines)调用 [audit_payments](../../labs/pandas-effective-price-at-order/payment_lines.py)。pandas 同时给出商品行入账差和每笔收款在各行的分配差。价格修订只影响参考价。
- 导出时可能并发更正，且各表在同一 MySQL 实例时，用[只读一致性快照](../../labs/mysql-order-discount-allocation/README.md#payment-snapshot)。[联调入口](../../labs/mysql-order-discount-allocation/verify_discount_audit.py)读取定稿行并运行[双连接示例](../../labs/mysql-order-discount-allocation/verify_payment_snapshot.py)。有缺失、冲突或混批先停批查源。更正另封一批，再对照原批重跑。

在仓库根目录的独立 Python 3.13 环境运行。前两条可单独核对[合成分录](../../labs/pandas-effective-price-at-order/verify_payment_lines.py)，最后一条另启临时 MySQL。

```sh
python3 -m pip install -r labs/pandas-effective-price-at-order/requirements.txt
python3 -B labs/pandas-effective-price-at-order/verify_payment_lines.py
sh labs/mysql-order-discount-allocation/verify.sh --audit
```

2026-12-22，macOS 26.5 arm64、Python 3.13.7、pandas 2.2.3、NumPy 2.2.6。离线查出 B1 四处一分钱错配。另用 MySQL 8.0.46 和 PyMySQL 1.1.2 联调，B2 回滚后无残留，提交后新读者看到零差异，B1 可复核。订单、报价和收款均为合成数据，未接支付渠道，未验证跨库快照或退款。

<a id="withdrawal"></a>

## 下单后才收到撤价，能沿用尚未过期的旧价吗？

先问清撤价的含义。如果通知表示从某时起暂停该仓该 SKU 的报价，建议保留撤价记录，参与两个时点的版本选择。若只作废一条错误修订、允许恢复上一版，用[指定版本回退](#cancel-revision)。

东仓第 0 秒报 1190 分，第 4 秒成交两行，单价分别为 1190 和 1200 分。第 7 秒收到从第 3 秒起暂停报价的通知。第 6 秒复核差额还是 0、10 分。第 7 秒复核，两行的 `then_delta` 仍是 0、10，`audit_status` 变为 `WITHDRAWN`，复核价和差额都留空。先暂停按这份参考价自动判差，保留成交快照和此前批次。删掉撤价行会重新命中 1190 分，填零会把整笔单价当成差额。

在订单行对账任务读完封存批次后调用 [reconcile](../../labs/pandas-effective-price-at-order/reconcile.py)，传入 `require_action=True`。显式区分有金额的 `SET` 与无金额的 `WITHDRAW`。当前胜出的事件是撤价时，保留其生效时间、首次接收时间和修订号。只有优先级更高且对该视角可见的定价才能恢复参考价。真实零价仍可比较。

见[接入、重跑与冲突恢复](../../labs/pandas-effective-price-at-order/README.md#withdrawal)和[撤价与重新定价测试](../../labs/pandas-effective-price-at-order/verify_withdrawal.py)。2026-12-19，macOS arm64、pandas 2.2.3 实跑合成订单和内存 CSV。另核对同一时点高版本更正只改变相关区间，后续零价和其他仓不受影响。无真实接收日志时无法证明下单时已经获知撤价。

<a id="cancel-revision"></a>

## 供应商只作废第二版，已经按第二版成交的订单算卖错了吗？

**先看下单时的可见价，再查作废回执。** 如果明确允许按版本回退，保留成交快照和全部报价。第 4 秒按 1290 分下单，第 7 秒收到第二版作废通知。下单时差额仍为 0，复核回到第一版 1190 分，差额为 +100 分。这个结果提示需要核查后来的作废，不能单凭它认定当时错收或自动退款。若是整段停报，改走[暂停报价](#withdrawal)。

在对账任务把同批次的订单、含动作的报价和独立作废表交给 [reconcile](../../labs/pandas-effective-price-at-order/reconcile.py)，用 `cancellations=voids` 传入按仓库、SKU、原生效时间和修订号定位的通知。多册报价还要传原价目表标识。作废时间取实际接收时点。查看 `then_revision`、`audit_revision`、两列差额和 `order_quote_cancelled_at`。重复通知取首次，回退不能延长报价寿命，也不能越过仍有效的暂停记录。目标不明或同版冲突时停批，核实后重新封存输入。

见[最小输入、命令和核账输出](../../labs/pandas-effective-price-at-order/README.md#cancel-revision)与[逐行核对](../../labs/pandas-effective-price-at-order/verify_cancellation.py)。2026-12-20 在 macOS arm64、pandas 2.2.3 实测合成数据，覆盖通知恰在下单时收到、重复投递、跨仓同号、回退到暂停或零价、全部作废。未验真实供应商接入、撤回作废通知或退款。

## 怎么运行和核对

从仓库根目录，在独立 Python 3.13 环境安装[依赖](../../labs/pandas-effective-price-at-order/requirements.txt)，再运行以下示例。

```sh
python3 -m pip install -r labs/pandas-effective-price-at-order/requirements.txt
python3 -B labs/pandas-effective-price-at-order/verify.py
python3 -B labs/pandas-effective-price-at-order/verify_replay.py
python3 -B labs/pandas-effective-price-at-order/verify_withdrawal.py
python3 -B labs/pandas-effective-price-at-order/verify_cancellation.py
```

[原示例](../../labs/pandas-effective-price-at-order/verify.py)应显示最近匹配误取 1490、向后取 1190。[回放示例](../../labs/pandas-effective-price-at-order/verify_replay.py)中 O1/a 当时差 0，复核差 −100。O1/b 当时已差 10，两行不能按 SKU 合并。[单版作废示例](#cancel-revision)另用 C1/a，成交 1290 分，原差额 0，作废后复核差额 +100 分。详见[输入、命令、结果及官方资料](../../labs/pandas-effective-price-at-order/README.md#receipt-cut)。

- 2026-12-07，Linux、Python 3.12.16、pandas 2.2.3，[原生效时间实测](https://github.com/mengxiangsama/middleware-component-lab/commit/e11a129cc3eaeb34b54a3f493a0cbb08f551950e)。验证未来价、跨仓、同刻修订与过期。
- 2026-12-19，macOS arm64、Python 3.13.7、pandas 2.2.3、NumPy 2.2.6。前两组均运行，原回放以逐行枚举核对 1056 次。撤价示例另核对 832 次。仅合成输入、真实 pandas 离线计算。未接线上报价、支付、优惠分摊、自动退款或并发发布。

要核对每天收盘时的估值看[日末卡价](card-price-as-of-day.md)。若要在提交订单时拦截失效优惠，查[限品券结算](coupon-scoped-threshold.md)。当前列表的最低价看[商城价格发布](catalog-sku-price-publication.md)。

<a id="integer-cent-audit"></a>

## 为什么行账差 1 分，Decimal 对账却显示相符？

创建 Decimal 不丢精度不等于加法也不丢。对于上游已确定到分的同币种金额，将已验的文本直接转整数分，再核对「行账合计减整单回执」。坏金额或资料缺失不出核对结果。差额为零仍不能替代逐行核对。

[接入说明](../../labs/python-order-audit-integer-cents/README.md) · [真实 CPython 对照](../../labs/python-order-audit-integer-cents/verify.py)。低精度下 ¥10,000.00 加 ¥0.01 抹掉 1 分；整数分保留差额，正确回执才归零。未联调真实账或数据库。

<a id="raw-clock"></a>

## 报价实际晚到，为什么核价却认为下单时已经收到？

**建议** 将原始时间文本交给 [reconcile](../../labs/pandas-effective-price-at-order/reconcile.py)，在 pandas 转成纳秒时间之前检查。旧版把晚到 0.1 纳秒的修订截成与下单同时，第一行参考价从 1190 变成 1290 分，制造了 100 分差异。

如果源系统本身只有纳秒精度且偏移明确，可以直接传带时区的时间对象。上游已截断时无法逆推先后，需找原始接收日志。来源要求更高精度时，应另定可比较的精确时间表示与同刻排序规则，本例拒绝该批。保留原成交快照，按同一复核截止和固定批次重跑，勿据此自动调账。

从仓库根按[依赖与输出](../../labs/pandas-effective-price-at-order/README.md#raw-clock)准备环境，运行 [时间边界回归](../../labs/pandas-effective-price-at-order/verify_clock.py) `python3 -B labs/pandas-effective-price-at-order/verify_clock.py`。2026-12-26，pandas 2.2.3，晚到 1 纳秒时下单参考价 1190 分，事后复核 1290 分。同刻则下单参考价 1290 分。未接线上报价源。

<a id="receipt-csv"></a>

## 渠道收款 CSV 里明明有 007 和 NA，为什么对账找不到这两笔钱？

**回到原文件，按渠道约定读取支付号。** 若渠道把 007 和 7 当作不同支付号，事后补零可能串单。只有合同明确 NA 是有效编号，才按原文保留。渠道把它当缺失标志时应先隔离核实。

在财务导入环节用 [read_receipts](../../labs/pandas-effective-price-at-order/payment_lines.py) 读取收款，再把来源封账计数、独立分配计划和实际分录交给[逐笔逐行核对](#payment-lines)。已有可信文本表可直接核对。缺原件时不要猜测支付号，也不要仅凭总额相等销账。

[测试数据及调用](../../labs/pandas-effective-price-at-order/verify_payment_lines.py) · [文件格式、命令与证据](../../labs/pandas-effective-price-at-order/README.md#receipt-csv)。2026-12-27，Python 3.13.7、pandas 2.2.3，临时 CSV 实际读入并核对，三行总额均平，发现四处渠道分配差异。未接真实渠道。

<a id="receipt-parts"></a>
## 渠道收款分片缺件，为什么笔数和总额都对？

第一份已列出银行卡和钱包两笔共 197 分。第二份只含重投，漏掉它仍能通过业务计数。若交付约定要求整批到齐，在渠道文件落地后先用 [read_parts](../../labs/pandas-effective-price-at-order/payment_lines.py) 对照独立清单，再按[收款分配](#payment-lines)核账。单份完整交付可沿用 [read_receipts](#receipt-csv)。

组合支付重发文件被替换时整批停止，保留各次到件，核实来源后按新批更正。单纯缺件补齐后再读，不能从本地文件反推应收清单。清单本身未经确认时仍待核查。

[安装、运行与输出](../../labs/pandas-effective-price-at-order/README.md#receipt-parts) · [分片与单文件对照](../../labs/pandas-effective-price-at-order/verify_payment_lines.py)。2026-12-29，Python 3.13.7、pandas 2.2.3。实测缺件被拦，补齐后 3 次交付对应 2 份文件、3 行、2 笔款，仍发现 4 处分配差异。未接真实渠道。

<a id="reinstate"></a>
## 报价作废通知被撤销，能直接删除作废记录吗？

**解决什么业务问题？** 第 7 秒作废了 1290 分的修订，订单 B 当时按 1190 分成交。第 8 秒恢复原修订。删除作废记录会把 B 下单时的可见报价也改成 1290 分。

**建议怎么使用？** 查误撤报价恢复后历史差价时，保留作废和恢复两条独立记录，把[恢复日志传给 reconcile](../../labs/pandas-effective-price-at-order/reconcile.py)。恢复只改变获知后的可用性，不能盖过后续生效的报价。永久作废用[原回退路径](#cancel-revision)。重新定价则发布新修订。

[复现与断言](../../labs/pandas-effective-price-at-order/verify_reinstatement.py) · [运行与核对](../../labs/pandas-effective-price-at-order/README.md#reinstate)。2026-12-30，pandas 2.2.3 离线验证。B 当时差额为零，恢复后复核差额为 −100 分。只供核查，未接真实供应商。

<a id="restore-payments"></a>
## 报价恢复要重摊优惠吗？

**解决什么业务问题？** 复查恢复报价后组合支付差额时，银行卡与钱包合计 197 分，三行实付也都能对上。只传作废记录会漏掉两行单价差异，只看行合计又会漏掉四处渠道错记。

**建议怎么使用？** 订单优惠已冻结时，保留原分摊。把作废和恢复记录同时传给 [audit_payments](../../labs/pandas-effective-price-at-order/payment_lines.py)，分别核对单价、行实付和每笔收款的归属。只有行级分录时用 [audit_discounted](../../labs/pandas-effective-price-at-order/discount_audit.py)，无法据此判断渠道错记。仅查单价用[恢复回放](#reinstate)。

[案例与断言](../../labs/pandas-effective-price-at-order/verify_payment_lines.py) · [执行与核对](../../labs/pandas-effective-price-at-order/README.md#restore-payments)。2026-12-30 pandas 2.2.3 离线实测。修正渠道分录后两行单价差异仍在，不能自动据此退款。
