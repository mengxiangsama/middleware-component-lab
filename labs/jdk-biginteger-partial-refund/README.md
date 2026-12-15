# JDK BigInteger：同一商品行分次退货不丢尾差

## 这个组件在项目中解决什么问题

某个商品行买了 3 件，优惠后**整行**实付 10.00 元。如果逐次退款都按 `1000 / 3` 向下取 333 分，三次退完只退 999 分。这里用结算时已确定的行实付作为总额，按累计已退件数先算应退，再减掉上一次的累计额；对同一累计件数，无论请求怎样分批，累计退款都一样。

## 怎么使用

1. 读取原始订单行的实付整数分和数量，不重新应用今天的券或价格。该规则适合同价格、同币种的一行商品；运费、赠品分组或逐件不同金额应有各自规则。
2. 算 `累计应退(n) = floor(行实付分 × n / 本行件数)`；本次应退 = 新累计应退 − 旧累计应退。例子用 JDK `BigInteger` 计算乘积，避免 `long` 乘法溢出，最终用 `longValueExact()` 转回分。
3. 业务侧在一个事务内以退款申请 ID 去重，并以行版本或锁保护累计数量和退款记录。正额调用支付渠道时使用稳定的退款单号并核对支付结果。分摊为零时仍要确认实际退件，见[零分退件与末件尾差](../../docs/scenarios/partial-refund-budget.md#zero-cash-return)和[H2 事务实测](../h2-refund-pending-line/README.md#zero-cash-return)。这个实验只有金额函数，不推断实际到账、并发正确性或税务口径。

从仓库根目录执行，需 JDK 21，无第三方依赖：

```sh
java labs/jdk-biginteger-partial-refund/Verify.java
```

| 同行数据 | 实测 |
| --- | --- |
| 1000 分、3 件，分 1+1+1 件退 | 333、333、334 分 |
| 同样 3 件，分 2+1 件退 | 666、334 分 |
| 1 分、3 件，先退 2 件 | 先退 0，最后一件退 1 |
| 退款超过剩余件数 | 拒绝 |
| 行实付为 Long.MAX_VALUE | 中间乘积安全；分两次之和为原值 |

Debian 13 x86_64、OpenJDK 21.0.13.1，另实测 1000 个固定随机种子的分批序列，累计额一致且不超限。与[整单优惠分摊](../go-decimal-invoice-discount/README.md)互补：上游先确定商品行的净额，本例只做已知净额后如何按件退。

参考：[Java 21 BigInteger 官方 API](https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/math/BigInteger.html) · [OpenJDK BigInteger 源码](https://github.com/openjdk/jdk21u/blob/master/src/java.base/share/classes/java/math/BigInteger.java)
