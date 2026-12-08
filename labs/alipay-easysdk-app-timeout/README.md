# 支付宝 App Pay：支付串里设置 15 分钟，不等于本地库存已安全到期

## 解决什么业务问题？

商城把最后一件库存预留 15 分钟。服务端给 App 返回支付宝支付串时需要带支付有效期，但此时用户可能还没提交到支付宝。不能把生成签名串成功当作渠道建单成功，也不能把一次「交易不存在」当作不会再扣款的证据。

## 建议怎么使用？

已使用 **Alipay EasySDK 2.2.3** 的 Java 服务，在已创建的本地订单上调用 App Pay，每次从 Factory 取新客户端。使用明确的本地库存到期时间和独立的支付对账路径，不让 SDK 的相对时间替代库存时间。金额从订单快照取值；金额若存整数分，用 `BigDecimal.valueOf(cents, 2).toPlainString()` 转成元，别对已是元的金额再次换算。

```xml
<dependency>
  <groupId>com.alipay.sdk</groupId>
  <artifactId>alipay-easysdk</artifactId>
  <version>2.2.3</version>
</dependency>
```

```java
// 进程启动时按官方文档配置 Factory；下方每单取新实例。
String orderString = Factory.Payment.App()
    .optional("timeout_express", "15m")
    .pay(subject, outTradeNo, amountYuan)
    .body;
```

1. **订单服务**先提交订单、金额/币种快照、商户订单号和库存预留时间。一个支付尝试用稳定的商户订单号；取消或过期后不再为该尝试签发新支付串。不要缓存已加可选参数的 App 客户端作为单例。
2. **App**拿到签名串后交给支付宝客户端。不要把客户端展示、取消结果或 `response.body` 当作扣款结论；不要在日志里输出完整签名串。
3. **到期服务**暂停发起新支付，并按[支付宝关于 App 支付串的说明](https://aipay.alipay.com/article/4334)查原商户单号。不存在、网络未知、待支付都不能当作确实未扣款；已有待支付交易才走对应关闭操作，关闭和支付仍可能竞争。用有限重查、对账或人工处理保留不明结果。
4. **回调/库存服务**按[支付对账](../../docs/scenarios/payment-notify-idempotency.md)与[条件关单](../../docs/scenarios/order-unpaid-timeout.md)分开处理。若业务选择在本地截止时先释库，不再按原预留发货，必须有可靠的迟到收款核查和补偿入口；晚到成功要核对权威证据，不自动重开、库存不再变动、不直接退款。如果不接受先释放后的迟到支付，就保持预留待核对，并给挂起订单设有界处理和告警。

已有其它支付 SDK 时，沿用对应文档中的 App 支付参数；本例只证明这份 Java EasySDK 的调用，不证明其它 SDK 的默认值。按照渠道、产品、版本确认相对时间的实际起算和绝对截止支持；本例的 `15m` 不代表签发后第 15 分钟恰好失效。

## 运行并核对

从仓库根执行。需要 Linux、JDK 21、curl、sha256sum、timeout，以及获取 Maven Central 测试依赖的网络；不需要支付宝账号、商户密钥、Docker、MySQL 或共享 Maven 缓存。脚本的固定旧依赖只用于复现该 SDK 版本，此处不是生产安全基线。

```sh
sh labs/alipay-easysdk-app-timeout/verify.sh
```

**2026-12-09，托管 Debian Linux x86_64，OpenJDK 21.0.13.1，EasySDK 2.2.3 / Kernel 1.0.12。** 临时 RSA 密钥只在内存，用 JDK 独立验证表单签名。新增 `timeout_express=15m` 在已签的 `biz_content` 里，金额仍为字符串 `19.90` 元，修改为 `16m` 后原签名不能通过。新 App 客户端无上一单的可选参数，复用旧实例会保留 `15m`。配置的本机回环网关连接数为 0。脚本退出删除独立临时 JAR；SLF4J 未安装日志实现的提示仅表示该例程不需要日志绑定。

没有调用支付宝沙箱或生产接口，没有验证渠道受理、实际扣款、计时起点、关闭/退款、真实回调或和 MySQL 联调。订单状态设计与下游实验各有各的证据。

**官方资料**：[EasySDK App 客户端源码](https://github.com/alipay/alipay-easysdk/blob/master/java/src/main/java/com/alipay/easysdk/payment/app/Client.java) · [App 支付参数、示例与金额单位](https://github.com/alipay/alipay-easysdk/blob/master/APIDoc.md#手机app支付) · [支付宝 App 支付串与关闭说明](https://aipay.alipay.com/article/4334)。
