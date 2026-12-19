# 订单成交价和事后查到的报价不一致，怎样核对？

**解决什么业务问题？** 10:00:04 下单时，订单行保存的单价为 1190 分。10:00:07 才收到一条从 10:00:00 起生效的 1290 分修订。第二天复核差了 100 分，如何分清下单时就有差异，还是后来的修订改变了参考价？

**建议怎么使用？** 保留订单行的成交快照。若报价允许迟到，分别按下单时和复核截止时已收到的资料，核对同一订单行。两次都排除下单后才生效的价格。例中的订单当时与可见报价相符，按后来的资料复核差额为 −100 分。差异交给业务核查，不能据此直接改成交记录或退款。

| 已有条件 | 选法与取舍 |
| --- | --- |
| 供应商仅作废一条错误修订，允许恢复之前的有效报价 | [按作废日志回退](#cancel-revision)。要能指明原版本和获知作废的时点。无需改写历史成交价。 |
| 某仓某款收到暂停报价通知，之后可能重新定价 | [按撤价和恢复事件回放](#withdrawal)。需要明确的动作、接收日志和修订顺序。撤价期间不再用旧报价计算差额。 |
| 只有定价，且有逐条报价的生效、接收时间和修订号 | 推荐[按两个时点回放](../../labs/pandas-effective-price-at-order/README.md#receipt-cut)。可以区分晚到修订与原有差异，需要可靠的接收历史和可复现的输入批次。 |
| 纯定价表，按时到达且不追溯，或只核对表内的事后参考价 | 用[按生效时间向后匹配](../../labs/pandas-effective-price-at-order/verify.py)。依赖更少，无法单凭这张表证明下单时知道什么。 |
| 无接收历史或无成交快照 | 缺接收历史时只做有条件的事后比对。快照缺失时保留未知，回查订单原始凭据。当前商品价无法补出历史实收。 |

## 在项目哪里接入

1. 在订单对账批次读取已封存的订单行与报价。先确认比较的是同币种、同税费和折扣口径的单位价格。订单号加行号唯一，仓库加 SKU 决定报价范围。若按会员、渠道或价目表分价，先按真实范围隔离。
2. 含撤价的来源必须保留动作列并启用下文的严格检查。调用 [reconcile](../../labs/pandas-effective-price-at-order/reconcile.py)。pandas 先排除复核截止以后才收到的资料，再按仓库和 SKU 向后匹配。生效时间优先，同一生效时间取最高可见修订。普通定价从生效起算，恰好 30 秒仍有效，超过 30 秒即过期。晚收不会续期，暂停报价也不会因超过 30 秒而失效。
3. 分别查看 `then_delta`、`audit_delta`，均为成交快照减参考单价。按订单行检查记录数。未知金额留空，真实零价可参与对比。同版同内容重投保留首次接收时点。金额或动作冲突时停止本批，保留原始凭据，核实后用纠正并重新封存的批次复核。并发导入需先封存一致的输入，脚本不负责锁定源库。

<a id="withdrawal"></a>

## 下单后才收到撤价，能沿用尚未过期的旧价吗？

先问清撤价的含义。如果通知表示从某时起暂停该仓该 SKU 的报价，建议保留撤价记录，参与两个时点的版本选择。若只作废一条错误修订、允许恢复上一版，用[指定版本回退](#cancel-revision)。

东仓第 0 秒报 1190 分，第 4 秒成交两行，单价分别为 1190 和 1200 分。第 7 秒收到从第 3 秒起暂停报价的通知。第 6 秒复核差额还是 0、10 分。第 7 秒复核，两行的 `then_delta` 仍是 0、10，`audit_status` 变为 `WITHDRAWN`，复核价和差额都留空。先暂停按这份参考价自动判差，保留成交快照和此前批次。删掉撤价行会重新命中 1190 分，填零会把整笔单价当成差额。

在订单行对账任务读完封存批次后调用 [reconcile](../../labs/pandas-effective-price-at-order/reconcile.py)，传入 `require_action=True`。显式区分有金额的 `SET` 与无金额的 `WITHDRAW`。当前胜出的事件是撤价时，保留其生效时间、首次接收时间和修订号。只有优先级更高且对该视角可见的定价才能恢复参考价。真实零价仍可比较。

见[接入、重跑与冲突恢复](../../labs/pandas-effective-price-at-order/README.md#withdrawal)和[撤价与重新定价测试](../../labs/pandas-effective-price-at-order/verify_withdrawal.py)。2026-12-19，macOS arm64、pandas 2.2.3 实跑合成订单和内存 CSV。另核对同一时点高版本更正只改变相关区间，后续零价和其他仓不受影响。无真实接收日志时无法证明下单时已经获知撤价。

<a id="cancel-revision"></a>

## 供应商只作废第二版，已经按第二版成交的订单算卖错了吗？

**先看下单时的可见价，再查作废回执。** 如果明确允许按版本回退，保留成交快照和全部报价。第 4 秒按 1290 分下单，第 7 秒收到第二版作废通知。下单时差额仍为 0，复核回到第一版 1190 分，差额为 +100 分。这个结果提示需要核查后来的作废，不能单凭它认定当时错收或自动退款。若是整段停报，改走[暂停报价](#withdrawal)。

在对账任务把同批次的订单、含动作的报价和独立作废表交给 [reconcile](../../labs/pandas-effective-price-at-order/reconcile.py)，用 `cancellations=voids` 传入按仓库、SKU、原生效时间和修订号定位的通知。作废时间取实际接收时点。查看 `then_revision`、`audit_revision`、两列差额和 `order_quote_cancelled_at`。重复通知取首次，回退不能延长报价寿命，也不能越过仍有效的暂停记录。目标不明或同版冲突时停批，核实后重新封存输入。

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
