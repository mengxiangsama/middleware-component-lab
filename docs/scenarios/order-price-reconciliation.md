# 订单成交价和事后查到的报价不一致，怎样核对？

**解决什么业务问题？** 10:00:04 下单时，订单行保存的单价为 1190 分。10:00:07 才收到一条从 10:00:00 起生效的 1290 分修订。第二天复核差了 100 分，如何分清下单时就有差异，还是后来的修订改变了参考价？

**建议怎么使用？** 保留订单行的成交快照。若报价允许迟到，分别按下单时和复核截止时已收到的资料，核对同一订单行。两次都排除下单后才生效的价格。例中的订单当时与可见报价相符，按后来的资料复核差额为 −100 分。差异交给业务核查，不能据此直接改成交记录或退款。

| 已有条件 | 选法与取舍 |
| --- | --- |
| 有逐条报价的生效、接收时间和修订号 | 推荐[按两个时点回放](../../labs/pandas-effective-price-at-order/README.md#receipt-cut)。可以区分晚到修订与原有差异，需要可靠的接收历史和可复现的输入批次。 |
| 报价按时到达且不追溯，或只想看给定报价表里的事后参考价 | 用[按生效时间向后匹配](../../labs/pandas-effective-price-at-order/verify.py)。依赖更少，无法单凭这张表证明下单时知道什么。 |
| 无接收历史或无成交快照 | 缺接收历史时只做有条件的事后比对。快照缺失时保留未知，回查订单原始凭据。当前商品价无法补出历史实收。 |

## 在项目哪里接入

1. 在订单对账批次读取已封存的订单行与报价。先确认比较的是同币种、同税费和折扣口径的单位价格。订单号加行号唯一，仓库加 SKU 决定报价范围。若按会员、渠道或价目表分价，先按真实范围隔离。
2. 调用 [reconcile](../../labs/pandas-effective-price-at-order/reconcile.py)。pandas 先排除复核截止以后才收到的资料，再按仓库和 SKU 向后匹配。生效时间优先，同一生效时间取最高可见修订。示例约定生效后 30 秒仍有效，第 31 秒过期，晚收不会续期。
3. 分别查看 `then_delta`、`audit_delta`，均为成交快照减参考单价。按订单行检查记录数。未知金额留空，真实零价可参与对比。重投保留首次接收时点，同版本异价停止本批，修复后用相同输入版本与截止时间重跑。并发导入需先封存一致的输入，脚本不负责锁定源库。

## 怎么运行和核对

从仓库根目录，在独立 Python 3.13 环境安装[依赖](../../labs/pandas-effective-price-at-order/requirements.txt)，再运行两组示例。

```sh
python3 -m pip install -r labs/pandas-effective-price-at-order/requirements.txt
python3 -B labs/pandas-effective-price-at-order/verify.py
python3 -B labs/pandas-effective-price-at-order/verify_replay.py
```

[原示例](../../labs/pandas-effective-price-at-order/verify.py)应显示最近匹配误取 1490、向后取 1190。[回放示例](../../labs/pandas-effective-price-at-order/verify_replay.py)中 O1/a 当时差 0，复核差 −100。O1/b 当时已差 10，两行不能按 SKU 合并。详见[输入、命令、结果及官方资料](../../labs/pandas-effective-price-at-order/README.md#receipt-cut)。

- 2026-12-07，Linux、Python 3.12.16、pandas 2.2.3，[原生效时间实测](https://github.com/mengxiangsama/middleware-component-lab/commit/e11a129cc3eaeb34b54a3f493a0cbb08f551950e)。验证未来价、跨仓、同刻修订与过期。
- 2026-12-19，macOS arm64、Python 3.13.7、pandas 2.2.3、NumPy 2.2.6。两组均运行，另以逐行枚举核对 1056 次。仅合成输入、真实 pandas 离线计算。未接线上报价、支付、优惠分摊、自动退款或并发发布。

要核对每天收盘时的估值看[日末卡价](card-price-as-of-day.md)。若要在提交订单时拦截失效优惠，查[限品券结算](coupon-scoped-threshold.md)。当前列表的最低价看[商城价格发布](catalog-sku-price-publication.md)。
