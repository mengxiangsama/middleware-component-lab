# 支付宝 EasySDK：第二笔部分退款怎样确认

**解决什么问题？** 实付 ¥99.99，第一笔已退 ¥60.00，第二笔申请 ¥39.99。退款接口的 `refund_fee=99.99` 是原交易累计成功退款额，不是第二笔的退款金额。把它当单笔金额，会把正常结果判成错账，或者重复记 ¥99.99。

**怎么用？** 保存原交易标识和每笔退款的固定请求号、应退分值。在 Java 支付适配器中用 EasySDK 请求退款；本方案选择统一按原退款号查单后记账，只把验签后、状态和交易身份及单笔金额全部对上的结果交给台账。重复查询不能重复加款。适配器不判断自己的额度够不够，额度仍由业务库按原付款控制。

## 1. 引入依赖，初始化支付适配器

```xml
<dependency>
  <groupId>com.alipay.sdk</groupId>
  <artifactId>alipay-easysdk</artifactId>
  <version>2.2.3</version>
</dependency>
```

单商户服务启动时初始化一次 `Factory.setOptions(config)`：填写 `appId`、`merchantPrivateKey`、`alipayPublicKey`（本例是公钥模式）、`signType=RSA2`、`protocol=https` 和签约环境对应的 `gatewayHost`。私钥从受控配置加载，不入库示例、不写日志。不要在多商户并发请求间反复覆盖全局 `Factory`。下方验证脚本自行生成本地测试密钥，并强制使用回环 HTTP，不需要支付宝账号。

## 2. 发起第二笔；有疑问时用原号查同一笔

退款号先和本地申请绑定并保存，再出网；同一原交易的不同退款不能共用请求号。下面是 EasySDK 2.2.3 的实际调用形状，每次新建 Common 客户端，以免链式参数残留：

```java
var sync = Factory.Payment.Common()
    .optional("out_request_no", refundId)
    .refund(outTradeNo, "39.99");
// 同步接口：getCode()、getFundChange()、getRefundFee()，不要用此累计金额记单笔。

// 在独立查单步骤里，始终沿用本地保存的原商户订单号与退款号。
var query = Factory.Payment.Common().queryRefund(outTradeNo, refundId);
```

- 退款同步回包：支付宝文档区分请求成功 `code=10000` 和资金变化 `fund_change=Y`。为让多笔退款用同一套金额证据，本方案即使收到 Y 也查单后才记账。N、字段缺失、断连或验签异常都不能依据此条回包释放占额。
- 查单回包：先经过 SDK 验签，再核对 `code=10000`、`refund_status=REFUND_SUCCESS`、原商户订单号、已保存的支付宝交易号、退款请求号和 `refund_amount`。金额按十进制字符串转整数分，精确匹配应退金额。暂缺状态、错号、差一分或结果不可验真，不当成功；保留原占额，延迟查单或对账，不换号重发。支付宝查单文档建议退款请求发出 10 秒以上再查；这不是超时或最终失败的判据。
- 接 MySQL 时，退款发起和查单都在数据库事务外；匹配的查单结果交给短事务按已保存的退款号幂等确认，网络重试不得新增成功流水。额度、落库和恢复可参考[独立的 MySQL 预算和回环 HTTP 例程](../mysql-partial-refund-budget/README.md#dispatch-http)。默认命令不启动 MySQL；另有 [EasySDK＋MySQL 同链路例程](../mysql-partial-refund-budget/README.md#dispatch-alipay)，验证拒绝错证据时占额仍在、匹配后只入账一次。

## 3. 运行并核对

```sh
sh labs/alipay-easysdk-partial-refund/verify.sh
```

需要 JDK 21、`curl`、`sha256sum` 和 `timeout`。脚本借用 [App Pay 例程的固定版本和 SHA-256 清单](../alipay-easysdk-app-timeout/artifacts.txt)临时下载 JAR，退出即清理，无需 Docker、Maven 缓存或安装 SDK。完整实现见 [Verify.java](Verify.java)。

2026-12-11 在 Linux x86_64 / OpenJDK 21.0.13.1 实测。预期关键输出：

```text
refund: first=60.00, second request=39.99, second cumulative refund_fee=99.99
same refund number/amount replay: code=10000 fund_change=N; query required
query rejected: [missing_status, wrong_refund_id, wrong_order, wrong_cent], invalid_signature
same-number query confirmed: REFUND_SUCCESS refund_amount=39.99 (3999 cents)
loopback HTTP: 3 refund + 6 query; all 9 request RSA2 signatures verified
```

本地回环 HTTP 桩验证第二笔发送 ¥39.99，但同步回包累计为 ¥99.99；同号同额重试的合成回包为 `fund_change=N`，不据此释放。查单返回 10000 却缺状态、串到第一笔、串订单或差一分钱时均不确认；坏签名由 SDK 拒绝，只有回包匹配的 ¥39.99 才被识别为第二笔成功证据。

官方参考：[EasySDK v2.2.3 Common 客户端](https://github.com/alipay/alipay-easysdk/blob/v2.2.3/java/src/main/java/com/alipay/easysdk/payment/common/Client.java)、[退款请求与累计金额](https://aipay.alipay.com/docs/subscribe/api-list/other-basic-interfaces/alipay-trade-refund.html)、[退款查询与单笔金额](https://aipay.alipay.com/docs/vibe-pay/ai-web-app-payment-qianyi/api-list/alipay-trade-fastpay-refund-query.html)。

**验证边界：** 使用真实 SDK 和合成签名回包，不联系支付宝或真实商户；没有执行实际退款、验证到账、线上 TLS、证书模式、自动退避或财务落账。
