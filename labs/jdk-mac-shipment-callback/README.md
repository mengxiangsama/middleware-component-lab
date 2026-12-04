# JDK HmacSHA256 校验承运商回调的原始字节

## 这个组件在项目中解决什么问题

承运商回调进来后，Java 网关先验签，再解析 JSON 或落库。如果先把中文、空格和换行重新序列化，业务内容看起来没变，签名也可能不匹配。JDK 的 `Mac` 负责对协议指定的原始字节计算 HMAC，`MessageDigest.isEqual` 用于比较签名字节。

预期是准确接收原始回调，拒绝修改过的字节、无效签名格式、错误密钥和超时间窗。验签通过不表示该业务事件尚未处理。

## 怎么使用

1. 使用含 `jdk.compiler` 的 JDK 21，不需要依赖。 [示例](ShipmentCallbackMac.java) 的**实验协议**签 `timestamp + "." + rawBody`，时间戳为十进制 UTC 秒，标签是 32 字节 HMAC-SHA256 的十六进制。接第三方时必须用其正式协议，不套用该格式。
2. 严格限制请求体大小，在 JSON 反序列化之前保留原始字节；使用服务端按来源配置的密钥验证，不将密钥或原始回调写进日志。JDK `Mac` 在本例每次初始化，不在并发请求之间共享有状态的实例。
3. 核对时间窗后再解析或处理。示例允许双方钟差不超过 5 分钟；较短窗口仍不能阻止窗口内重放。入库和触发发货时仍应用经验证的业务事件 ID 做持久幂等。生产密钥需由密钥管理系统提供，示例密钥只用公开测试向量。

```sh
java labs/jdk-mac-shipment-callback/ShipmentCallbackMac.java
```

## 怎么核对结果

Debian 13 x86_64 云电脑、OpenJDK 21.0.13.1。先对照 RFC 4231 测试向量，再固定时钟运行独立回调夹具。

| 输入 | 实测结果 |
| --- | --- |
| 原始 UTF-8 字节，含中文和空格 | 通过；去掉空格但保留同一签名则失败 |
| 错密钥或格式非法的签名 | 拒绝 |
| 前后 300 秒、前后 301 秒 | 300 秒通过，301 秒拒绝 |
| 相同回调在时间窗内再次到达 | 仍通过签名检查，因此入库幂等是独立步骤 |

未调用真实支付或承运商服务，也未实现生产密钥轮换、代理转发或入库。

- [JDK Mac API](https://docs.oracle.com/en/java/javase/21/docs/api/java.base/javax/crypto/Mac.html) · [OpenJDK Mac 实现入口](https://github.com/openjdk/jdk/blob/jdk-21-ga/src/java.base/share/classes/javax/crypto/Mac.java) · [RFC 4231 HMAC 测试向量](https://www.rfc-editor.org/rfc/rfc4231)
