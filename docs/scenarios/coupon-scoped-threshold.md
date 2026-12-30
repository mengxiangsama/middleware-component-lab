# 限品优惠券门槛：只算适用商品

**解决什么问题？** 结算页购物车总额达到 100 元，但只有 10 元商品在券的 SPU 范围内，不能给这张限品满百券。全场券和限品券要各算自己的合资格金额。

**怎么使用？** 优先让 MySQL 按券范围匹配勾选行，再对行金额求和。服务端用最新报价计算建议券，创建订单时在同库事务内校验报价版本、重新计价、条件核销并建单。只有单券时可按实际可减排序。若还可叠加全单满减，先确定按券前还是券后判门槛，再把不选券也加入候选，比较最终应付。券和满减必须一起生效时，用同一组合版本发布，避免把分次查询的旧活动和新券拼成未发布过的价格。

重启后旧门槛重新生效，查[规则恢复](#preview-restart)。同一笔小计被重复算入门槛时，查[购物车行号](#cart-line-id)。若限品券改范围时突然可用，见[预览固定规则版本](#scoped-preview)。如果券额已经算好，查[建单保存各行分摊](#discount-line-snapshot)。报价和定稿把一分钱分给不同行时，查[行号排序和分层核对](#numeric-line-ties)。

| 方案 | 适合什么情况、有哪些取舍 | 证据 |
| --- | --- | --- |
| MySQL 8.0 / InnoDB：独立范围表 + `EXISTS` | 购物车报价和候选券同库；按券连接到必要行。空限品范围不变成全场，等价明细仍逐行加。大量候选券需实测查询计划，不承诺规模性能。 | [建表、SQL、命令和结果](../../labs/mysql-coupon-scope/README.md) |
| MySQL 8.0 / InnoDB：一次分类生成两份列表 | 同一结算页要展示可用与不可用且解释原因；以用户券为粒度分类，预览不核销。 | [两列表重复的实测](../../labs/mysql-coupon-scope/README.md#coupon-lists) · [分类 SQL](../../labs/mysql-coupon-scope/coupon-lists.sql)：同一张券只进一个列表，区分金额不足和无适用商品。 |
| MySQL 8.0 / InnoDB：改价与核销事务 | 购物车、发券记录和订单同库。先锁购物车、选中券规则，再锁用户券，同一结算重试回放原结果；改价需同锁和版本规则，不能信客户端金额。 | [核销、并发与回滚](../../labs/mysql-coupon-scope/README.md#确认下单与核销) · [下单源码](../../labs/mysql-coupon-scope/redeem_lab.py) |
| MySQL 8.0：券行锁后复核截止点 | 承诺的是实际占券决定时有效。先锁住用户券，再用新的数据库语句判时并占券；已提交订单先按原请求回放。 | [真实锁等待跨到期](../../labs/mysql-coupon-scope/README.md#coupon-expiry-lock) · [可运行验证](../../labs/mysql-coupon-scope/expiry_lab.py)；不承诺提交或支付时仍有效。 |
| MySQL 8.0：券规则版本 + 适用范围同事务发布 | 运营可改变当前券规则且业务允许影响已发券；购物车和规则分别校验，过期只重新报价 | [MySQL 双向争锁、范围切换和回放](../../labs/mysql-coupon-scope/README.md#coupon-policy-version)，不含活动同步变更。 |
| MySQL 8.0：一张券 + 一档全单满减 | 允许叠加时按各选项重新算活动门槛，比较最终应付；不选券也可保留全单优惠。门槛口径和叠加规则由业务确定。 | [报价 SQL 实测，含相差一分钱的反例](../../labs/mysql-coupon-scope/README.md#order-promotion)，不占券、不建单。 |
| MySQL 8.0：活动版本校验 + 叠加核销同事务 | 活动改价与建单同库，允许共享锁校验规则；旧价重新确认，用户选券不被静默替换。 | [活动变更、建单、回滚和重试实测](../../labs/mysql-coupon-scope/README.md#promotion-checkout) · [事务示例](../../labs/mysql-coupon-scope/promotion_checkout_lab.py) |
| MySQL 8.0：券与满减共用一个发布版本 | 两套规则必须同一时刻生效，且由同一个库的所有写路径遵守同一根行；用一致快照预览，提交时锁版本并复算。 | [联动发布与错价对照](../../labs/mysql-coupon-scope/README.md#promotion-bundle) · [运行例程](../../labs/mysql-coupon-scope/promotion_bundle_lab.py)：¥75、错误拼接 ¥80、新版 ¥70；旧版拒绝，无重复用券。 |
| Java 服务按订单行计算 | 适合定价和优惠规则横跨多个服务的情况。必须传服务端可信的行 ID、SPU、金额和一致的规则版本，避免前后报价口径分叉。 | 仅设计候选；本轮未验证 Java 或跨服务。 |

接入位置：登录态、购物车勾选行和候选券 → MySQL 按 SPU 取明细小计 → 服务端按规则计算并返回最终应付 → 下单端用最新行和券状态重新校验。两条 50 元商品行不是重复数据；不要按金额去重。无范围的旧字段若业务明确定义为全场，可迁为显式 `ALL`；未知或坏配置不能自动变成全场。

2026-12-08 在真实 MySQL 8.0.46 上核对混合商品、恰到门槛、重新定价以及两种错误 SQL 的结果。同日另测共享购物车锁的改价、同券并发、核销回滚和重复提交。该次没有验证促销。2026-12-09 另用真实 MySQL 验证一张券叠一档整单满减的报价：110 元按券前门槛选 15 元券、按券后选 10 元券，按券后降一分则不选券更省。同日另验一档活动的版本修改与下单争锁、旧版本拒绝、确认选项事务落单和重试回放。[按行分摊和部分退款](../../labs/mysql-partial-refund-budget/README.md#line-allocation)使用另一套隔离 MySQL 夹具验证整数尾差与退款预算，不等同于上述结算下单例程已联通支付或售后。同日还验证可变限品券规则的独立 [MySQL 事务](../../labs/mysql-coupon-scope/README.md#coupon-policy-version)，不等同于券规则和活动一起改；2026-12-10 另验同库联动发布、回滚、双向争锁及重复提交。未验证多活动、Java Mapper、锁超时重试或跨库。参见 [MySQL InnoDB](../components/database-connectivity.md#mysql-innodb)、[后续待办](backlog.md)。

如果问题发生在**订单已经占券后**，例如未付款超时如何退券、旧关单重投会不会退掉下一单的券，单机 SQLite 双券看[整批退券](#return-pair)，MySQL 看[原占用退券方案](order-unpaid-timeout.md#timeout-coupon-return)与[独立 MySQL 8.0 实测](../../labs/mysql-timeout-coupon-return/README.md)。它不决定优惠门槛或已付款退款后的退券规则。

如果不是购物车使用资格，而是[到期券从券包两个页签消失](coupon-wallet-expiry.md)，统一券包展示状态，结算仍按当前时间校验。

<a id="cart-line-id"></a>
## 购物车同款同价两行，限品券门槛该算几次？

按服务端购物车行号判断。两条独立行各算一次。同一行重复出现时，哪怕金额相同也拒绝本次预览，重新拉取勾选行后再算，避免掩盖上游拼接错误。如果只拿到商品和小计，先确认数据源能保证每行唯一。商品范围在报价中途变化另查[预览固定规则版本](#scoped-preview)。

单进程 Python 预览可用 [quote_cart](../../labs/tomllib-coupon-cent-config/preview.py)。2026-12-25，CPython 3.13.7，门槛 29 分，重复行修正后只有 15 分，两个不同编号的同款各 15 分则可用。[重放和并发测试](../../labs/tomllib-coupon-cent-config/verify_preview.py) · [运行与证据](../../labs/tomllib-coupon-cent-config/README.md#cart-line-id)。建单仍要在数据库复核并核销。

<a id="scoped-preview"></a>
## 限品券热更新时，两版都不达标却提示能用

若单进程 Python 预览从本机 TOML 取规则，把门槛精确转成分，与适用商品集合按同一版本发布。每次只取一份规则，不能每遍历一行就重读文件。无效更新保留旧值并告警。多实例报价或真正核销时仍需上方同库方案，提交时复核服务端规则。

[配置和证据](../../labs/tomllib-coupon-cent-config/README.md#scoped-preview) · [预览实现](../../labs/tomllib-coupon-cent-config/preview.py) · [并发验证](../../labs/tomllib-coupon-cent-config/verify_preview.py) · [金额回归](../../labs/tomllib-coupon-cent-config/verify.py)。执行 `python3 -B labs/tomllib-coupon-cent-config/verify_preview.py`。2026-12-24，Python 3.13.7 实测逐行读文件误算 127 分；固定快照后，旧版 28 分未满 29，新版 99 分未满 100。未连接 MySQL，也未核销。

<a id="revoke-vs-checkout"></a>

## 后台撤券与用户下单同时发生

只允许撤未占用券时，撤销与结算锁同一张已发券。撤销先赢则下单拒用；订单先占用则拒撤且原订单不变。运营操作存原结果，同号改券冲突。停发模板、退款后返券、重新发券均是独立政策。

[接入和实测](../../labs/mysql-coupon-revocation-race/README.md) · [启动](../../labs/mysql-coupon-revocation-race/verify.sh) · [DDL](../../labs/mysql-coupon-revocation-race/schema.sql) · [事务断言](../../labs/mysql-coupon-revocation-race/verify_revoke.py)。MySQL 8.0.46 双向真实等待、回滚和租户隔离已验；未联调真实商城、支付或审批。

<a id="discount-line-snapshot"></a>

## 叠加优惠后要按商品行退款，先保存原来每行实付

只有在允许叠加并且明确先券后整单分摊时，用限品券范围内的原价做第一层基数，再用各行券后余额做第二层基数。比例取整数后按余数、原行号分完尾差。建单同事务保存两类分摊，日后按原行实际可退额，而不是重新套当下活动。无法确定历史金额时别拿现价补造。

[运行与边界](../../labs/mysql-order-discount-allocation/README.md) · [MySQL 分摊 SQL](../../labs/mysql-order-discount-allocation/allocation.sql) · [定稿原行与回滚实测](../../labs/mysql-order-discount-allocation/verify_allocation.py)。2026-12-17，MySQL 8.0.46：200－1－2＝197 分，三个原行应付 50/50/97，限品券没落到不适用行。商品报价变更后重放仍还原原行。已有定稿分摊，要判断原单价或实收是否有误，查[优惠前核价与折后逐行对账](order-price-reconciliation.md#discount-audit)。退款执行另见[原付款退预算](partial-refund-budget.md)。

已付款订单如约定「全件退回＋全退实付才返原券」，见[实付全退但商品未退齐](partial-refund-budget.md#paid-coupon-return)。这不是未付超时退占用，也不决定结算是否可用券。

<a id="numeric-line-ties"></a>

## 报价和下单总额相同，为什么券的一分钱给了不同行？

先查两个阶段的**行号类型和并列顺序**。例如第 2、10 行都能用券且各 51 分，另有不适用的第 11 行 98 分。分 1 分券时，字符串顺序先给 10，数字顺序先给 2。再分 1 分满减，整单都是 198 分，第 2 行应付却分别是 51 和 50 分。改成满减 2 分，连逐行应付都一样，此时要分别比较两类优惠。

- 预览和建单都能共用数据库计算时，优先复用[定稿分摊](#discount-line-snapshot)。只有单层优惠且业务约定文本行号时，可用 [Go 单层分摊](../../labs/go-decimal-invoice-discount/discount.go)。
- 已有 Go 报价服务、MySQL 用数字行号时，用 [AllocateStacked](../../labs/go-decimal-invoice-discount/stacked.go) 先分限品券，再按券后余额分满减。两层都按数字行号处理同余。提交前核对报价版本和各层金额，差异需重新确认。锁主行定稿，失败回滚，重试先读原定稿。已付款单沿用原快照。
- [运行命令、依赖及输出](../../labs/go-decimal-invoice-discount/README.md#numeric-line-ties) · [两种排序对照](../../labs/go-decimal-invoice-discount/stacked_test.go) · [Go 与 MySQL 逐行比对](../../labs/mysql-order-discount-allocation/verify_go.py)。2026-12-22，Go 1.24.2、decimal v1.6.0 与 MySQL 8.0.46 在同批 37 组报价上逐行吻合，另 5 组共同拒绝。未验证线上报价、实收、退款执行或历史账目更正。

<a id="scope-concat"></a>

## 把限品券 SPU 聚成逗号列表，为什么无关商品也被算进去了？

聚合结果有长度上限。真实 MySQL 8.0 把 `7,12345` 截成 `7,123` 时，后面仍是合法数字，按该串报价会错发给 123、漏掉 12345。范围应保存在关系表，用 `EXISTS` 按 SPU 逐行匹配后再合计；显式全场与空限品必须分开。怀疑旧串已截断时，需要可信原始范围，不用推测补齐。

[依赖与 MySQL 命令](../../labs/mysql-coupon-scope/README.md#scope-concat) · [真实 SQL 对照](../../labs/mysql-coupon-scope/scope_concat_lab.py) · [关系报价](../../labs/mysql-coupon-scope/quote.sql)。本例只做报价，不覆盖核销、旧数据回填或线上配置。

<a id="promotion-tier-conflict"></a>

## 满减同一门槛写成 100.0 和 100.00，怎么避免改导入顺序就改价？

同一活动、同一版本且按“只取最高已达门槛”计价时，先校验整版配置再替换。原始 BigDecimal 做哈希去重看数值和小数位，TreeMap 按数值排序却只保留一个键；不要用后到的行覆盖前一行。发布前统一人民币分位并拒绝重复，保留旧规则。不同活动、允许叠加或按最大减额的政策不是这种冲突。

[接入与实测](../../labs/jdk-promotion-tier-conflict/README.md) · [可运行 Java](../../labs/jdk-promotion-tier-conflict/Verify.java)。真实 JDK 21 查看错误报价 ¥82/¥88，修正前旧版维持 ¥90，修正后同一 ¥100 报 ¥85；没有运行数据库或实际订单。

<a id="promotion-tiers"></a>

## 一张券叠一个多档满减，面额最大的券反而不省钱

**解决什么？** 购物车 110 元，券后满 95 减 5、满 100 减 25。15 元券把门槛金额降到 95 元，反不如只减 10 元后再减 25 元。

**怎么用？** 把各张可用券和“不选券”视为独立报价，按同一发布版本计算每项达成的最高一档，再比最终应付。这是同一个活动不叠档，不能用于多个活动同时累加。该查询只供预览；提交要走下文的锁版本、复算与原子核销。

[接入与命令](../../labs/mysql-coupon-scope/README.md#promotion-tiers) · [MySQL 查询](../../labs/mysql-coupon-scope/promotion-tiers-quote.sql) · [规则版本表](../../labs/mysql-coupon-scope/promotion-tiers-schema.sql) · [真库对照](../../labs/mysql-coupon-scope/promotion_tiers_lab.py)。MySQL 8.0.46 实测 110 元选 10 元券付 75，少一分不选反而最省，规则切换时老快照和新读保持各自完整。


<a id="promotion-tier-checkout"></a>
## 券后跨档，下单时怎样确保不换券、不叠档、不用旧价？

**建议锁发布版本并复用预览算法，但只核销用户明确选的那张券。** 购物车服务负责版本，活动根记录负责挡并发发布，同库事务负责占券和保存订单快照。若没有多档要求，原[单档核销](../../labs/mysql-coupon-scope/README.md#promotion-checkout)更简单；多活动叠加或各规则分库不是本例。

结算接入 [多档 place](../../labs/mysql-coupon-scope/promotion_tier_checkout_lab.py) 和 [成交快照表](../../labs/mysql-coupon-scope/promotion-tier-order.sql)。提交携确认金额及车、活动版本；过期或金额不同不占券，重新报价确认。选券保持不变，保存最高达到的一档；事务失败回滚；同车同确认重放读原记录。运行 `sh labs/mysql-coupon-scope/verify.sh --promotion-tier-checkout`，见[参数、顺序与实测](../../labs/mysql-coupon-scope/README.md#promotion-tier-checkout)。

2026-12-22 MySQL 8.0.46 实测：110 元用户明确选 15 元券时只减 95 元档，v2 应付 89 元；选 10 元券才达到 100 元档、应付 75 元。版本争锁两个方向、旧确认价、标券后失败回滚及换版后同确认重放均核对。未验真实结算渠道或支付后退券。

<a id="promotion-tier-expiry"></a>

## 已选券等锁到期，另一张券同价也不要自动替换

推荐在 MySQL 中先锁已选券，复核仅该选项，再用新语句取数据库 UTC 时间决定是否占用。到期拒绝建单，另一张券即使实付相同也不占用；已经提交的原请求则先查原回执。把无期限和有效期未知分开，不能从 NULL 猜。纯报价可以提前筛选，不能替代提交锁后核对。

运行 `sh labs/mysql-coupon-scope/verify.sh --promotion-tier-checkout`。2026-12-22 云端 MySQL 8.0.46 实测排队跨截止：同价 ¥75 的券不替换，0 订单、0 占用；已提交的 ¥75 订单在券到期和活动改版后仍回旧结果。[接入与证据](../../labs/mysql-coupon-scope/README.md#promotion-tier-expiry) · [显式期限状态](../../labs/mysql-coupon-scope/promotion-tier-validity.sql) · [结算及锁等待验证](../../labs/mysql-coupon-scope/promotion_tier_checkout_lab.py)。未验线上发券合同或实际支付。

<a id="json-multivalue-scope"></a>

## 按商品找可用券候选，MySQL JSON 数组能走索引吗？

已经按 JSON 整数数组保存券范围、且只按单个 SPU 找候选时，可以试 InnoDB 多值索引与 `MEMBER OF`。明确分开全场、空范围和坏数据。新设计需要外键、反查或经常改成员时优先用关系表。候选结果不代表整单达门槛，结算仍复核适用商品金额和券状态。

[接入、最小查询与运行](../../labs/mysql-coupon-scope/README.md#json-multivalue-scope) · [DDL](../../labs/mysql-coupon-scope/json-scope-index.sql) · [MySQL 实际匹配与 EXPLAIN](../../labs/mysql-coupon-scope/json_scope_index.py)。8.0.46 实测相邻大 ID 不混淆，空限定不放行，限定查询选择多值索引。未验线上迁移或性能。

<a id="overlapping-coupons"></a>
## 两张限品券部分重叠，第二张还能按原价凑门槛吗？

先核实活动合同。允许按固定顺序叠加、门槛按前券扣减后的余额判定、每张必须足额抵扣时，在服务端报价入口逐券分摊。第二张只加总自己可用的商品行余额。若不允许叠加就比较单券，若要求自动选最省组合，这个入口只验证一种顺序。

[Go 报价入口](../../labs/go-decimal-invoice-discount/coupons.go) · [门槛和换序断言](../../labs/go-decimal-invoice-discount/coupons_test.go) · [接入、命令与结果](../../labs/go-decimal-invoice-discount/README.md#overlapping-coupons)。2026-12-26，Go 1.24.2 与 shopspring/decimal v1.6.0 实测本地报价。单券加全单优惠的[数据库定稿](#discount-line-snapshot)不能证明多券核销已联调。

<a id="coupon-atomic"></a>
## 两单抢同一张券，怎样避免第二张失败却扣掉第一张？

建单返回金额但重开后查不到订单时，先查[事务模式](#checkout-mode)。单机小店的冻结报价、券和订单共用 SQLite 文件时，先按[固定顺序报价](#overlapping-coupons)，再把建单、报价失效和所有券的条件更新放在同一写事务。更新不足一行就回滚全部。重试先查已提交订单，[核对用户、报价、应付金额和全部用券](#checkout-interruption)，不能因报价已用就误报失败。它会串行写入。跨库券服务需另做预占与补偿。

[Go 报价](../../labs/go-decimal-invoice-discount/cmd/quoteexample/main.go) · [SQLite 核销](../../labs/go-decimal-invoice-discount/redeem.py) · [双连接争写](../../labs/go-decimal-invoice-discount/verify_redeem.py) · [接入、命令和输出](../../labs/go-decimal-invoice-discount/README.md#coupon-atomic)。2026-12-26，Go 1.24.2 和 SQLite 3.50.4 本地联调，未验支付或过期退券。

<a id="preview-restart"></a>

## 限品券服务重启后，为什么原来不可用的券又显示可用？

内存里的版本检查只能管到进程退出。若部署目录可能回退，单机预览可把最近接受的完整规则写进独立 SQLite 文件。重启后先从该库取规则，候选 TOML 只有更高版本且校验通过时才能替换。

- 部署端保证配置始终最新时，沿用[内存快照](#scoped-preview)可省去每次预览的数据库读取和解析。必须跨机统一或实际核销时，沿用同库事务并在提交时复核。
- [StoredPreview](../../labs/tomllib-coupon-cent-config/preview.py)只负责本地预览。数据库缺失时停止给出可用结论，先恢复可信版本。若数据库和配置一起回档，本方案无法发现。
- [重启测试](../../labs/tomllib-coupon-cent-config/verify_restart.py) · [配置、命令与输出](../../labs/tomllib-coupon-cent-config/README.md#preview-restart)。2026-12-28，Python 3.13.7、SQLite 3.50.4。旧文件使内存版按 A 满 29 分通过，恢复版仍按 B 满 100 分拒绝 99 分。未接生产结算或跨机同步。

<a id="checkout-mode"></a>
## 双券建单已返回应付金额，为什么关连接后订单消失？

单机 Go 报价与 SQLite 核销共用冻结报价时，在 Python 建单入口先检查事务模式。该实现依赖连接上下文提交显式开启的事务。Python 3.12 起若传入 autocommit=True，返回金额后仍可能没有提交。新版在写入前拒绝不兼容连接。只要报价时无需写订单；跨库核销另需预占与补偿。

旧调用结果未知时先停止后续扣款，确认原事务已结束，再用独立连接按原订单号核对订单、报价和全部券。状态一致才重放或重试，出现部分落账先对账，禁止换号重扣。

[核销入口](../../labs/go-decimal-invoice-discount/redeem.py) · [重开测试](../../labs/go-decimal-invoice-discount/verify_redeem.py) · [配置、命令与实测](../../labs/go-decimal-invoice-discount/README.md#checkout-mode)

<a id="checkout-interruption"></a>
## 双券下单进程退出，怎样区分重试和人工核对？

订单、不可变报价和券在同一 SQLite 文件时，结算服务用原用户、订单号与报价号重试 [checkout](../../labs/go-decimal-invoice-discount/redeem.py)。未提交则整笔重试，已提交则核对分摊快照、应付金额、报价状态和实际占券集合。少券、多券、错归属都应停止，不能凭订单存在就返回成功，也不能盲目补扣。

[子进程中断与异常副本](../../labs/go-decimal-invoice-discount/verify_redeem.py) · [2026-12-30 Go 报价与 SQLite 3.50.4 联调](../../labs/go-decimal-invoice-discount/README.md#checkout-interruption)。仅核对本地建单，不判断支付到账，取消退券和跨库补偿需另行设计。

<a id="return-pair"></a>
## 双券订单未付款关闭后，旧通知重放会退掉新单的券吗？

仅适用于同库且两张券都允许恢复使用的活动。确认付款通道已关闭且未付款后，调用 [finalize](../../labs/go-decimal-invoice-discount/redeem.py) 原子记录终态并释放原订单持有的全部券。原报价保持失效。重复通知先核对终态凭证，不再操作券。结果未知继续占用，支付和关单证据冲突则停止并核账。

[回滚与复用测试](../../labs/go-decimal-invoice-discount/verify_redeem.py) · [2026-12-30 Go 报价、SQLite 3.50.4 证据](../../labs/go-decimal-invoice-discount/README.md#return-pair)。未接真实支付。需要同时处理到期扫描和库存时，另看 [MySQL 关单退券](order-unpaid-timeout.md#timeout-coupon-return)。
