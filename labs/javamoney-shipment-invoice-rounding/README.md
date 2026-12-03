# JavaMoney + Moneta 按单据汇总发货费用

## 项目中解决什么问题

发货系统按重量分摊费用时，每行金额可能比结算币种多保留几位小数。示例账单约定先汇总同币种的原始费用，再舍入整张单据。若把每行先舍入再相加，这两种计算顺序可能得到不同总额。JavaMoney 将币种与金额一起传递，Moneta 提供加法和舍入实现。

## 怎么一起用

1. Maven 引入 `javax.money:money-api:1.1` 和 `org.javamoney.moneta:moneta-core:1.4.5`。用 `Monetary.getCurrency("USD")` 取得币种，再用 `Money.of(new BigDecimal("2.325"), currency)` 构造费用行。 [实验 POM](pom.xml)
2. 单据服务从该币种的零金额开始，用 `MonetaryAmount.add` 累加费用。同一金额对象带着币种，Moneta 对不同币种的直接相加抛出 `MonetaryException`。
3. 用 `RoundingQueryBuilder` 指定单据币种及示例约定的 `HALF_UP`，取得 `MonetaryRounding`，在汇总后用 `total.with(rounding)` 应用一次。Moneta 根据所选币种采用相应小数位，本例 USD 为两位、JPY 为零位。 [汇总代码](src/main/java/io/github/middlewarelab/invoicemoney/ShipmentInvoice.java) · [Moneta 1.4.5 舍入实现](https://github.com/JavaMoney/jsr354-ri/blob/1.4.5/moneta-core/src/main/java/org/javamoney/moneta/spi/DefaultRoundingProvider.java)

## 运行与验证

在仓库根目录使用 JDK 17 执行。

```bash
./mvnw -B -ntp -f labs/javamoney-shipment-invoice-rounding/pom.xml clean test
```

在 macOS ARM64、OpenJDK 17.0.16、JavaMoney API 1.1 和 Moneta 1.4.5 实测三项通过，金额全部来自代码中的合成测试数据。

| 输入 | 实测结果 |
| --- | --- |
| USD 2.325 与 USD 1.325 | 先汇总后舍入为 USD 3.65，逐行舍入后相加为 USD 3.66 |
| 两笔 JPY 100.25 | 汇总为 200.50，按 JPY 小数位和 `HALF_UP` 得到 JPY 201 |
| 将 JPY 费用加入 USD 单据 | 抛出 `Currency mismatch: USD/JPY` |

参阅 [JSR 354 Money and Currency API](https://jcp.org/en/jsr/detail?id=354) 和 [Moneta 1.4.5 发布说明](https://github.com/JavaMoney/jsr354-ri/releases/tag/1.4.5)。
